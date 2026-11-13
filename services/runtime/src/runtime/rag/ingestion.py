"""Bounded deterministic text ingestion, immutable index verification and current ACL."""

from __future__ import annotations

import hashlib
import os
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api import auth
from runtime.api.auth import Principal
from runtime.quality.common import digest
from runtime.rag.models import RagChunk, RagDocument
from runtime.state import db

PARSER_VERSION = "synthetic-txt-char512-overlap64-v1"


def current_human(principal: Principal) -> Principal:
    if (
        os.environ.get("RUNTIME_SYNTHETIC_RAG") != "1"
        or auth.settings.runtime_env != "dev"
        or db.engine.url.get_backend_name() != "sqlite"
        or not auth.settings.auth_required
    ):
        raise HTTPException(503, "local signed synthetic RAG profile unavailable")
    if (
        principal.auth_method != "user"
        or not principal.subject.startswith("human:")
        or not principal.token
        or (principal.actor is not None and (not principal.client_id or principal.actor != "app:" + principal.client_id))
    ):
        raise HTTPException(403, "synthetic RAG requires the current signed terminal human")
    return principal


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk_text(content: str) -> list[dict[str, Any]]:
    # Exact Unicode character offsets; no normalization hides uploaded byte changes.
    return [
        {
            "ordinal": n,
            "start": start,
            "end": min(start + 512, len(content)),
            "text": content[start : start + 512],
            "sha256": sha(content[start : start + 512]),
        }
        for n, start in enumerate(range(0, len(content), 448))
    ]


def index_digest(content: str, chunks: list[dict[str, Any]]) -> str:
    return digest({"parser_version": PARSER_VERSION, "content_sha256": sha(content), "chunks": chunks})


def allowed(row: RagDocument, principal: Principal) -> bool:
    return (
        row.tenant_id == principal.tenant_id
        and row.active
        and bool(principal.subject in row.subjects or principal.groups.intersection(row.groups) or principal.roles.intersection(row.roles))
    )


def metadata(row: RagDocument) -> dict[str, Any]:
    result = {
        "document_id": row.document_id,
        "version": row.version,
        "filename": row.filename,
        "sha256": row.index_digest,
        "content_sha256": row.content_sha256,
        "parser_version": row.parser_version,
        "status": "indexed",
        "synthetic": True,
        "chunk_count": len(chunk_text(row.content)),
        "byte_length": len(row.content.encode("utf-8")),
    }

    if row.vector_index is not None and row.vector_digest is not None:
        from runtime.rag.vectors import DIMENSIONS, MODEL

        result.update(vector_index_digest=row.vector_digest, embedding_model=MODEL, embedding_dimensions=DIMENSIONS)
    if row.neural_index is not None and row.neural_digest is not None:
        model = row.neural_index.get("models", {})
        result.update(
            neural_index_digest=row.neural_digest,
            embedding_manifest_digest=model.get("embedding_digest"),
            reranker_manifest_digest=model.get("reranker_digest"),
        )
    return result


async def authorized_document(
    session: AsyncSession,
    principal: Principal,
    document_id: str,
    version: str = "1",
    sha256: str | None = None,
) -> RagDocument:
    user = current_human(principal)
    row = await session.get(RagDocument, document_id, populate_existing=True)
    if row is None or row.version != version or not allowed(row, user):
        raise HTTPException(404, "RAG document unavailable")
    verified, _ = await load_verified_document(session, document_id, version, sha256)
    if not allowed(verified, user):
        raise HTTPException(404, "RAG document unavailable")
    # Integrity verification awaits chunks after refreshing its identity row.
    # Freeze values, not that mutable ORM identity; a second connection can
    # revoke or change the source during that await. Keep the return contract.
    fields = ("document_id", "tenant_id", "owner", "version", "filename", "content", "content_sha256",
              "index_digest", "parser_version", "vector_digest", "vector_index", "neural_digest", "neural_index")
    try:
        verified_stamp = digest({field: getattr(verified, field) for field in fields})
    except (ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(409, "RAG source snapshot invalid") from exc
    current = await session.get(RagDocument, document_id, populate_existing=True)
    if current is None or not allowed(current, user):
        raise HTTPException(404, "RAG document unavailable")
    try:
        if digest({field: getattr(current, field) for field in fields}) != verified_stamp:
            raise HTTPException(409, "RAG source changed during verification")
    except (ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(409, "RAG source snapshot invalid") from exc
    return current


def stored_subject_allowed(row: RagDocument, tenant_id: str, subject: str) -> bool:
    """Internal report eligibility only; never infers groups/roles or grants content access."""
    return row.tenant_id == tenant_id and row.active and subject in row.subjects


async def load_verified_document(
    session: AsyncSession,
    document_id: str,
    version: str = "1",
    sha256: str | None = None,
) -> tuple[RagDocument, list[RagChunk]]:
    """Internal integrity primitive, NOT an authorization or public content API."""
    row = await session.get(RagDocument, document_id, populate_existing=True)
    if row is None or row.version != version:
        raise HTTPException(404, "RAG document unavailable")
    expected = chunk_text(row.content)
    chunks = list((await session.scalars(select(RagChunk).where(RagChunk.document_id == document_id).order_by(RagChunk.ordinal))).all())
    actual = [{key: getattr(chunk, key) for key in ("ordinal", "start", "end", "text", "sha256")} for chunk in chunks]
    if (
        row.parser_version != PARSER_VERSION
        or row.content_sha256 != sha(row.content)
        or actual != expected
        or row.index_digest != index_digest(row.content, expected)
        or (sha256 is not None and sha256 != row.index_digest)
        or any(chunk.chunk_id != f"{document_id}:{chunk.ordinal}" for chunk in chunks)
    ):
        raise HTTPException(409, "RAG index integrity mismatch")
    return row, chunks
