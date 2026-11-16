"""Explicit authorization and search of a fixed local synthetic index."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from runtime.api.auth import Principal, current_principal
from runtime.quality.routes import QualityRoute
from runtime.rag.ingestion import allowed, authorized_document, current_human
from runtime.rag.kb import AgentSnapshotPayload
from runtime.rag.models import RagDocument
from runtime.rag.retrieval import RagError, config_of, retrieve
from runtime.state import db

router = APIRouter(prefix="/v1/rag", tags=["Local synthetic RAG"], route_class=QualityRoute)


class Validate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: dict[str, Any]
    # Optional so the legacy single-document contract is unchanged; required in practice by the
    # KB dispatch below (fail-closed when absent). Same request shape as /v1/rag/kb/validate (R-5).
    agent: AgentSnapshotPayload | None = None


class Search(Validate):
    query: str = Field(min_length=1, max_length=2000)


def _source_stamp(document: RagDocument) -> str:
    """Internal exact source/index snapshot; never exposes source bytes."""
    fields = ('document_id', 'tenant_id', 'version', 'filename', 'content', 'content_sha256',
              'index_digest', 'parser_version', 'vector_digest', 'vector_index', 'neural_digest', 'neural_index')
    try:
        value = json.dumps({field: getattr(document, field) for field in fields}, ensure_ascii=False,
                           sort_keys=True, allow_nan=False, separators=(',', ':'))
    except (ValueError, TypeError, RecursionError) as exc:
        raise RagError('RAG_CONFIG_INVALID', 'RAG source snapshot invalid') from exc
    return hashlib.sha256(value.encode()).hexdigest()


@router.post("/validate")
async def validate(body: Validate, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    if config_of(body.config) is None:
        from runtime.rag import kb

        try:
            kb_reference = kb.reference_of(body.config)
        except kb.KbError as exc:
            raise HTTPException(409, f"{exc.code}: {exc}") from exc
        if kb_reference is not None:
            # R-KB dispatch (B2 handoff ①) now shares the KB authority's snapshot resolver and
            # risk constraints (R-5): a caller that cannot produce a snapshot is rejected
            # fail-closed instead of bypassing the gate. Legacy single-document path below is
            # untouched.
            async with db.SessionLocal() as session:
                try:
                    snapshot = await kb.require_agent_snapshot(
                        session,
                        principal,
                        body.agent.agent_id if body.agent is not None else None,
                        body.agent.version if body.agent is not None else None,
                        pending_config=body.agent.config if body.agent is not None else None,
                    )
                    return await kb.validate_reference(session, principal, body.config, agent=snapshot)
                except HTTPException as exc:
                    code = (exc.headers or {}).get("X-KB-Code", "KB_REJECTED")
                    session.add(
                        kb.denial_audit(
                            principal,
                            code,
                            body.config,
                            agent_id=body.agent.agent_id if body.agent is not None else None,
                            agent_version=body.agent.version if body.agent is not None else None,
                        )
                    )
                    await session.commit()
                    raise HTTPException(exc.status_code, exc.detail, headers={"X-KB-Code": code}) from exc
    try:
        reference = config_of(body.config)
        if reference is None:
            raise RagError("RAG_CONFIG_INVALID", "indexed RAG reference required")
        async with db.SessionLocal() as session:
            document = await authorized_document(session, principal, reference.document_id, reference.version, reference.sha256)
            # authorized_document refreshes its row during awaited integrity
            # checks. Recheck the returned row, not only its earlier ACL image.
            if not allowed(document, principal):
                raise HTTPException(404, 'RAG document unavailable')
            source_stamp = _source_stamp(document)
            if reference.search is not None:
                from runtime.rag.vectors import VectorIndexError

                try:
                    if reference.search.neural is not None:
                        from runtime.rag.neural_index import verify_for_reference as verify_neural_reference

                        await verify_neural_reference(session, document, reference.search.vector_index_digest, reference.search.neural)
                    else:
                        from runtime.rag.vectors import verify_for_reference

                        await verify_for_reference(session, document, reference.search.vector_index_digest)
                except VectorIndexError as exc:
                    raise RagError(exc.code, "RAG vector index not accepted") from exc
            from runtime.rag.generation_policy import validate_reference

            validate_reference(reference)
            await authorized_document(session, principal, reference.document_id, reference.version, reference.sha256)
            # Integrity verification itself awaits chunks after refreshing the
            # document. Finish with a fresh row read, then no more source awaits.
            current = await session.get(RagDocument, reference.document_id, populate_existing=True)
            if current is None or not allowed(current, principal):
                raise HTTPException(404, 'RAG document unavailable')
            if _source_stamp(current) != source_stamp:
                raise RagError('RAG_SOURCE_CHANGED', 'RAG source or index changed during validation')
        return {"protocol": "synthetic-rag-v1", "reference": reference.model_dump(exclude_none=True)}
    except RagError as exc:
        raise HTTPException(409, f"{exc.code}: {exc}") from exc


@router.post("/search")
async def search(body: Search, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    try:
        result = await retrieve(body.config, body.query, principal)
        from runtime.rag.generation_policy import complete

        result = await complete(result, body.query)
        # Re-authorize after inference before returning any source or generated text.
        async with db.SessionLocal() as session:
            reference = result.reference
            await authorized_document(session, principal, reference.document_id, reference.version, reference.sha256)
        return {**result.payload(), "answer": result.answer}
    except RagError as exc:
        raise HTTPException(409, f"{exc.code}: {exc}") from exc


@router.get("/documents/{document_id}/access")
async def access_state(document_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """Owner-only recovery read remains available after the owner revokes consumption."""
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, str(document_id), populate_existing=True)
        if row is None or row.tenant_id != principal.tenant_id or row.owner != principal.subject:
            raise HTTPException(404, "RAG document unavailable")
        return {"document_id": row.document_id, "active": row.active, "subjects": row.subjects, "groups": row.groups, "roles": row.roles}
