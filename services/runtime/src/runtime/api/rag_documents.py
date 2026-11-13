"""Signed-human synthetic text upload and current document authorization."""

from __future__ import annotations

from typing import Annotated, Any, Literal, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError

from runtime.api.auth import Principal, current_principal
from runtime.api.resource_mounts import Access
from runtime.quality.common import digest
from runtime.quality.routes import QualityRoute
from runtime.rag import vectors
from runtime.rag.ingestion import authorized_document, chunk_text, current_human, index_digest, metadata, sha
from runtime.rag.models import RagChunk, RagDocument
from runtime.state import db

router = APIRouter(prefix="/v1/rag", tags=["Local synthetic RAG documents"], route_class=QualityRoute)


class Upload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    filename: str = Field(min_length=5, max_length=128, pattern=r"^[^/\\\x00-\x1f]+\.txt$")
    content: str = Field(min_length=1, max_length=65536)
    synthetic: Literal[True]

    @field_validator("synthetic", mode="before")
    @classmethod
    def explicit_synthetic(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("explicit synthetic true required")
        return True

    @model_validator(mode="after")
    def text_limit(self) -> Upload:
        try:
            data = self.content.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("valid UTF-8 text required") from exc
        if len(data) > 65536 or "\x00" in self.content or not self.content.strip():
            raise ValueError("nonempty UTF-8 text without NUL, maximum 64 KiB required")
        return self


@router.post("/documents", status_code=201)
async def upload(body: Upload, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    request_digest = digest(body.model_dump(mode="json"))
    query = select(RagDocument).where(
        RagDocument.tenant_id == principal.tenant_id, RagDocument.owner == principal.subject, RagDocument.request_id == str(body.request_id)
    )
    async with db.SessionLocal() as session:
        existing = await session.scalar(query)
        if existing:
            if existing.request_digest != request_digest:
                raise HTTPException(409, "RAG upload request payload mismatch")
            await authorized_document(session, principal, existing.document_id)
            return metadata(existing)
        chunks = chunk_text(body.content)
        document_id = str(uuid4())
        vector_index = vectors.build_index(document_id, "1", index_digest(body.content, chunks), chunks)
        row = RagDocument(
            document_id=document_id,
            tenant_id=principal.tenant_id,
            owner=principal.subject,
            filename=body.filename,
            content=body.content,
            content_sha256=sha(body.content),
            index_digest=index_digest(body.content, chunks),
            version="1",
            vector_index=vector_index,
            vector_digest=digest(vector_index),
            subjects=[principal.subject],
            groups=[],
            roles=[],
            request_id=str(body.request_id),
            request_digest=request_digest,
        )
        session.add(row)
        await session.flush()
        session.add_all([RagChunk(chunk_id=f"{document_id}:{chunk['ordinal']}", document_id=document_id, **chunk) for chunk in chunks])
        session.add(
            db.Audit(
                actor=principal.subject,
                act=principal.actor,
                tenant_id=principal.tenant_id,
                auth_method=principal.auth_method,
                action="rag.document.upload",
                object=f"rag:{document_id}",
                result="indexed",
                detail={"sha256": row.index_digest, "chunk_count": len(chunks), "synthetic": True},
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            existing = await session.scalar(query)
            if existing is None or existing.request_digest != request_digest:
                raise HTTPException(409, "RAG upload request conflict") from None
            await authorized_document(session, principal, existing.document_id)
            return metadata(existing)
        return metadata(row)


@router.get("/documents")
async def catalog(principal: Principal = Depends(current_principal), limit: Annotated[int, Query(ge=1, le=20)] = 20) -> dict[str, Any]:
    from runtime.rag.ingestion import allowed

    current_human(principal)
    async with db.SessionLocal() as session:
        rows = list(
            (
                await session.scalars(
                    select(RagDocument)
                    .where(RagDocument.tenant_id == principal.tenant_id)
                    .order_by(RagDocument.created_at.desc(), RagDocument.document_id)
                    .limit(200)
                )
            ).all()
        )
        return {"items": [metadata(row) for row in rows if allowed(row, principal)][:limit], "complete": False}


@router.get("/documents/{document_id}")
async def document(document_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        return metadata(await authorized_document(session, principal, str(document_id)))


@router.get("/documents/by-request/{request_id}")
async def by_request(request_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await session.scalar(
            select(RagDocument).where(
                RagDocument.tenant_id == principal.tenant_id,
                RagDocument.owner == principal.subject,
                RagDocument.request_id == str(request_id),
            )
        )
        if row is None:
            raise HTTPException(404, "RAG upload unavailable")
        await authorized_document(session, principal, row.document_id)
        return metadata(row)


@router.put("/documents/{document_id}/access")
async def access(document_id: UUID, body: Access, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, str(document_id), populate_existing=True)
        if row is None or row.tenant_id != principal.tenant_id or row.owner != principal.subject:
            raise HTTPException(404, "RAG document unavailable")
        row.active, row.subjects, row.groups, row.roles = body.active, body.subjects, body.groups, body.roles
        session.add(
            db.Audit(
                actor=principal.subject,
                act=principal.actor,
                tenant_id=principal.tenant_id,
                auth_method=principal.auth_method,
                action="rag.document.access",
                object=f"rag:{document_id}",
                result="updated",
                detail={
                    "active": body.active,
                    "subject_count": len(body.subjects),
                    "group_count": len(body.groups),
                    "role_count": len(body.roles),
                },
            )
        )
        await session.commit()
        return {"document_id": row.document_id, "active": row.active, "updated": True}


@router.get("/documents/{document_id}/chunks")
async def document_chunks(document_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        row = await authorized_document(session, principal, str(document_id))
        chunks = list(
            (await session.scalars(select(RagChunk).where(RagChunk.document_id == str(document_id)).order_by(RagChunk.ordinal))).all()
        )
        return {
            "document": metadata(row),
            "items": [{key: getattr(chunk, key) for key in ("chunk_id", "ordinal", "start", "end", "text", "sha256")} for chunk in chunks],
        }


@router.post("/documents/{document_id}/vector-index")
async def ensure_vector_index(document_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """Explicit owner backfill for old documents; an existing index is never overwritten."""
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await authorized_document(session, principal, str(document_id))
        if row.owner != principal.subject:
            raise HTTPException(404, "RAG document unavailable")
        chunks = list(
            (await session.scalars(select(RagChunk).where(RagChunk.document_id == row.document_id).order_by(RagChunk.ordinal))).all()
        )
        if row.vector_index is not None or row.vector_digest is not None:
            try:
                vectors.verify_index(row, chunks)
            except vectors.VectorIndexError as exc:
                raise HTTPException(409, "RAG vector index integrity mismatch") from exc
            return metadata(row)
        index = vectors.build_index(row.document_id, row.version, row.index_digest, chunks)
        # Compare-and-set makes concurrent explicit backfills immutable.
        from sqlalchemy import update

        result = await session.execute(
            update(RagDocument)
            .where(
                RagDocument.document_id == row.document_id,
                RagDocument.vector_index.is_(None),
                RagDocument.vector_digest.is_(None),
            )
            .values(vector_index=index, vector_digest=digest(index))
        )
        if cast(CursorResult[Any], result).rowcount != 1:
            raise HTTPException(409, "RAG vector index changed; read current document")
        session.add(
            db.Audit(
                actor=principal.subject,
                act=principal.actor,
                tenant_id=principal.tenant_id,
                auth_method=principal.auth_method,
                action="rag.document.vector-index",
                object=f"rag:{row.document_id}",
                result="indexed",
                detail={"vector_index_digest": digest(index), "embedding_model": vectors.MODEL},
            )
        )
        await session.commit()
        await session.refresh(row)
        return metadata(row)
