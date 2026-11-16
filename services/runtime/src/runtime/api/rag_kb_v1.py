"""R-KB knowledge-base factory API: wizard, immutable index versions, recall workbench, EvalSet, D8 contract.

All routes live under the NEW ``/v1/rag/kb`` prefix; the legacy ``/v1/rag/*`` surface and
its objects are untouched (Q1). The Console web dev proxy already forwards ``/v1`` to this
service, so no Console forwarding module is required for B1.

Design contract for B1 (gateway-catalog adapter):
- three-state discipline: unknown endpoints are 404/405 by routing, unavailable profile 503;
- every list/detail payload is server-computed from authoritative rows;
- rejection codes are stable ``KB_*`` strings carried in ``X-KB-Code`` and the JSON ``code`` field.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from runtime.api.auth import Principal, current_principal
from runtime.api.resource_mounts import Access
from runtime.quality.routes import QualityRoute
from runtime.rag import kb
from runtime.rag.ingestion import current_human
from runtime.rag.kb import (
    EMBEDDING_NEURAL,
    EMBEDDING_SYNTHETIC,
    KB_MAX_DOC_BYTES,
    KB_MAX_DOCUMENTS,
    KbError,
    RagKb,
    RagKbDocument,
    RagKbEvalSet,
    RagKbEvalSetOperation,
    RagKbIndexVersion,
    authorized_kb,
    build_version_index,
    chunk_inventory,
    chunking_version_of,
    load_documents,
    load_version,
    mount_contract,
    owned_kb,
    validate_reference,
    verify_version,
    version_members,
)
from runtime.rag.kb import (
    recall as kb_recall,
)
from runtime.state import db

router = APIRouter(prefix="/v1/rag/kb", tags=["Local synthetic knowledge-base factory"], route_class=QualityRoute)

DENIAL_ACTION = kb.DENIAL_ACTION
DENIAL_PROTOCOL = kb.DENIAL_PROTOCOL


def _audit(principal: Principal, action: str, object_: str, result: str, detail: dict[str, Any]) -> db.Audit:
    return db.Audit(
        actor=principal.subject,
        act=principal.actor,
        tenant_id=principal.tenant_id,
        auth_method=principal.auth_method,
        action=action,
        object=object_,
        result=result,
        detail=detail,
    )


# ---- KB CRUD ----


class CreateKb(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    name: str = Field(min_length=1, max_length=128)
    chunking: kb.ChunkingConfig | None = None

    @field_validator("name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("knowledge base name required")
        return value


def _kb_view(row: RagKb, documents: int, versions: int, mounts: int) -> dict[str, Any]:
    return {
        "kb_id": row.kb_id,
        "name": row.name,
        "owner": row.owner,
        "chunking": row.chunking,
        "chunking_version": chunking_version_of(row.chunking),
        "revision": row.revision,
        "active_version": row.active_version,
        "status": "ready" if row.active_version is not None else "no_index",
        "document_count": documents,
        "index_version_count": versions,
        "mount_count": mounts,
        "active": row.active,
        "subjects": row.subjects,
        "groups": row.groups,
        "roles": row.roles,
        "created_at": row.created_at.isoformat(),
    }


async def _mount_counts(session, principal: Principal) -> dict[str, int]:
    rows = (
        await session.execute(
            select(db.AgentVersion.agent_id, db.AgentVersion.config).where(db.AgentVersion.tenant_id == principal.tenant_id).limit(5000)
        )
    ).all()
    counts: dict[str, int] = {}
    for _, config in rows:
        reference = (config or {}).get("synthetic_rag_kb") if isinstance(config, dict) else None
        if isinstance(reference, dict) and isinstance(reference.get("kb_id"), str):
            counts[reference["kb_id"]] = counts.get(reference["kb_id"], 0) + 1
    return counts


@router.post("/kbs", status_code=201)
async def create_kb(body: CreateKb, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    async with db.SessionLocal() as session:
        existing = await session.scalar(
            select(RagKb).where(
                RagKb.tenant_id == principal.tenant_id, RagKb.owner == principal.subject, RagKb.request_id == str(body.request_id)
            )
        )
        if existing is not None:
            documents = len(await load_documents(session, existing.kb_id))
            versions = len(
                list((await session.scalars(select(RagKbIndexVersion.version).where(RagKbIndexVersion.kb_id == existing.kb_id))).all())
            )
            mounts = await _mount_counts(session, principal)
            return _kb_view(existing, documents, versions, mounts.get(existing.kb_id, 0))
        row = RagKb(
            kb_id=str(uuid4()),
            tenant_id=principal.tenant_id,
            owner=principal.subject,
            name=body.name,
            chunking=(body.chunking or kb.ChunkingConfig()).model_dump(),
            revision=1,
            active_version=None,
            active=True,
            subjects=[principal.subject],
            groups=[],
            roles=[],
            request_id=str(body.request_id),
            request_digest=kb.canonical(body.model_dump(mode="json")),
        )
        session.add(row)
        session.add(_audit(principal, "rag.kb.create", "ragkb:" + row.kb_id, "created", {"name": row.name, "revision": 1}))
        await session.commit()
        return _kb_view(row, 0, 0, 0)


@router.get("/kbs")
async def list_kbs(principal: Principal = Depends(current_principal), limit: Annotated[int, Query(ge=1, le=50)] = 50) -> dict[str, Any]:
    current_human(principal)
    async with db.SessionLocal() as session:
        rows = list(
            (
                await session.scalars(
                    select(RagKb).where(RagKb.tenant_id == principal.tenant_id).order_by(RagKb.created_at.desc(), RagKb.kb_id).limit(200)
                )
            ).all()
        )
        mounts = await _mount_counts(session, principal)
        items = []
        for row in rows:
            documents = len(list((await session.scalars(select(RagKbDocument.kb_doc_id).where(RagKbDocument.kb_id == row.kb_id))).all()))
            versions = len(
                list((await session.scalars(select(RagKbIndexVersion.version).where(RagKbIndexVersion.kb_id == row.kb_id))).all())
            )
            items.append(_kb_view(row, documents, versions, mounts.get(row.kb_id, 0)))
        return {"items": items[:limit], "mount_count_source": "agent_version_rows"}


@router.get("/kbs/{kb_id}")
async def kb_detail(kb_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        row = await authorized_kb(session, principal, str(kb_id))
        documents = await load_documents(session, row.kb_id)
        versions = list(
            (
                await session.scalars(
                    select(RagKbIndexVersion).where(RagKbIndexVersion.kb_id == row.kb_id).order_by(RagKbIndexVersion.version.desc())
                )
            ).all()
        )
        mounts = await _mount_counts(session, principal)
        evalsets = list(
            (
                await session.scalars(select(RagKbEvalSet).where(RagKbEvalSet.kb_id == row.kb_id).order_by(RagKbEvalSet.created_at.desc()))
            ).all()
        )
        return {
            **_kb_view(row, len(documents), len(versions), mounts.get(row.kb_id, 0)),
            "documents": [
                {
                    "kb_doc_id": document.kb_doc_id,
                    "filename": document.filename,
                    "format": document.format,
                    "parse_status": document.parse_status,
                    "content_sha256": document.content_sha256,
                    "byte_length": len(document.content.encode("utf-8")),
                    "created_at": document.created_at.isoformat(),
                }
                for document in documents
            ],
            "index_versions": [_version_view(version) for version in versions],
            "evalsets": [_evalset_view(evalset) for evalset in evalsets],
        }


class EditKb(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=128)
    chunking: kb.ChunkingConfig | None = None
    expected_revision: int = Field(ge=1, strict=True)


@router.put("/kbs/{kb_id}")
async def edit_kb(kb_id: UUID, body: EditKb, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """Edit draft-level defaults only; existing index versions are immutable snapshots."""
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await owned_kb(session, principal, str(kb_id))
        if row.revision != body.expected_revision:
            raise HTTPException(409, "knowledge base changed; reload and retry")
        if body.name is not None:
            row.name = body.name
        if body.chunking is not None:
            row.chunking = body.chunking.model_dump()
        row.revision += 1
        session.add(_audit(principal, "rag.kb.edit", "ragkb:" + row.kb_id, "updated", {"revision": row.revision}))
        await session.commit()
        return {"kb_id": row.kb_id, "revision": row.revision, "chunking": row.chunking, "name": row.name}


@router.put("/kbs/{kb_id}/access")
async def kb_access(kb_id: UUID, body: Access, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """Owner-only ACL management; same Access contract as the legacy document surface."""
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await owned_kb(session, principal, str(kb_id))
        row.active, row.subjects, row.groups, row.roles = body.active, body.subjects, body.groups, body.roles
        session.add(
            _audit(
                principal,
                "rag.kb.access",
                "ragkb:" + row.kb_id,
                "updated",
                {
                    "active": body.active,
                    "subject_count": len(body.subjects),
                    "group_count": len(body.groups),
                    "role_count": len(body.roles),
                },
            )
        )
        await session.commit()
        return {"kb_id": row.kb_id, "active": row.active, "updated": True}


# ---- wizard step 1: document upload (TXT/MD) ----


class UploadDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    filename: str = Field(min_length=5, max_length=128, pattern=r"^[^/\\\x00-\x1f]+\.(txt|md)$")
    content: str = Field(min_length=1, max_length=65536)
    synthetic: Literal[True]

    @field_validator("synthetic", mode="before")
    @classmethod
    def explicit_synthetic(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("explicit synthetic true required")
        return True

    @model_validator(mode="after")
    def text_bounds(self) -> UploadDocument:
        try:
            data = self.content.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("valid UTF-8 text required") from exc
        if len(data) > KB_MAX_DOC_BYTES or "\x00" in self.content or not self.content.strip():
            raise ValueError(f"nonempty UTF-8 text without NUL, maximum {KB_MAX_DOC_BYTES} bytes required")
        return self


@router.post("/kbs/{kb_id}/documents", status_code=201)
async def upload_document(kb_id: UUID, body: UploadDocument, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await owned_kb(session, principal, str(kb_id))
        existing = await session.scalar(
            select(RagKbDocument).where(RagKbDocument.kb_id == row.kb_id, RagKbDocument.request_id == str(body.request_id))
        )
        if existing is not None:
            if existing.request_digest != kb.canonical(body.model_dump(mode="json")):
                raise HTTPException(409, "knowledge base document request payload mismatch")
            return _document_view(existing)
        if len(await load_documents(session, row.kb_id)) >= KB_MAX_DOCUMENTS:
            raise HTTPException(409, f"knowledge base is bounded to {KB_MAX_DOCUMENTS} documents")
        duplicate = await session.scalar(
            select(RagKbDocument).where(RagKbDocument.kb_id == row.kb_id, RagKbDocument.filename == body.filename)
        )
        if duplicate is not None:
            raise HTTPException(409, "knowledge base document filename already exists; versions are immutable, remove and re-add instead")
        document = RagKbDocument(
            kb_doc_id=str(uuid4()),
            kb_id=row.kb_id,
            tenant_id=principal.tenant_id,
            owner=principal.subject,
            filename=body.filename,
            format=body.filename.rsplit(".", 1)[1],
            content=body.content,
            content_sha256=kb._sha(body.content),
            parse_status="parsed",
            request_id=str(body.request_id),
            request_digest=kb.canonical(body.model_dump(mode="json")),
        )
        session.add(document)
        session.add(
            _audit(
                principal,
                "rag.kb.document.upload",
                f"ragkb:{row.kb_id}",
                "parsed",
                {"kb_doc_id": document.kb_doc_id, "filename": document.filename, "content_sha256": document.content_sha256},
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise HTTPException(409, "knowledge base document concurrent request conflict") from None
        return _document_view(document)


def _document_view(document: RagKbDocument) -> dict[str, Any]:
    return {
        "kb_doc_id": document.kb_doc_id,
        "filename": document.filename,
        "format": document.format,
        "parse_status": document.parse_status,
        "content_sha256": document.content_sha256,
        "byte_length": len(document.content.encode("utf-8")),
    }


@router.get("/kbs/{kb_id}/documents")
async def list_documents(kb_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        row = await authorized_kb(session, principal, str(kb_id))
        documents = await load_documents(session, row.kb_id)
        return {"kb_id": row.kb_id, "items": [_document_view(document) for document in documents]}


@router.delete("/kbs/{kb_id}/documents/{kb_doc_id}")
async def remove_document(kb_id: UUID, kb_doc_id: UUID, principal: Principal = Depends(current_principal)) -> Any:
    """Remove a member document — QR04 policy (a): referenced members are refused, not deleted.

    Index versions are immutable snapshots whose recorded members must keep existing for the
    version to stay reproducible. A document that is still a member of ANY version (active or
    retired) is therefore rejected with 409 ``KB_DOCUMENT_REFERENCED`` + the referencing version
    list + actionable guidance, and nothing is deleted. A document no version references is
    physically deleted (no soft delete / no stored content copy / no extra table), and the KB
    revision advances so in-flight builds bound to the old document set fail explicitly
    (``KB_REVISION_CHANGED``) instead of silently freezing a smaller member set.

    Authorization is unchanged: only the owner can delete (consumers get 404), and revoking KB
    access still blocks reading the retained history — retention never grants read access.
    """
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await owned_kb(session, principal, str(kb_id))
        document = await session.get(RagKbDocument, str(kb_doc_id))
        if document is None or document.kb_id != row.kb_id:
            raise HTTPException(404, "knowledge base document unavailable")
        referencing = await kb.referencing_versions(session, row.kb_id, document.kb_doc_id)
        if referencing:
            versions = [{"version": item.version, "status": item.status} for item in referencing]
            # One audit row per rejected attempt, no content copy (QR04-N8).
            session.add(
                _audit(
                    principal,
                    "rag.kb.document.remove",
                    f"ragkb:{row.kb_id}",
                    "denied",
                    {
                        "kb_doc_id": document.kb_doc_id,
                        "filename": document.filename,
                        "reason_code": "KB_DOCUMENT_REFERENCED",
                        "referenced_versions": versions,
                        "zero_side_effects": True,
                    },
                )
            )
            await session.commit()
            # 结构化拒绝体：HTTPException 会经全局 handler 把 dict detail 转成 str 并覆写 code=CONFLICT
            # （真实后端验收 I-Q-01 发现），故直接返回 JSONResponse 保留 {code, referenced_versions, action}。
            return JSONResponse(
                status_code=409,
                content={
                    "code": "KB_DOCUMENT_REFERENCED",
                    "message": (
                        f"document '{document.filename}' is referenced by {len(versions)} immutable index "
                        "version(s) and cannot be removed"
                    ),
                    "kb_id": row.kb_id,
                    "kb_doc_id": document.kb_doc_id,
                    "filename": document.filename,
                    "referenced_versions": versions,
                    "action": (
                        "build a new index version that excludes this document first "
                        "(POST /v1/rag/kb/kbs/{kb_id}/index-versions with document_ids not containing it), "
                        "then remove the document"
                    ),
                },
                headers={"X-KB-Code": "KB_DOCUMENT_REFERENCED"},
            )
        filename = document.filename
        await session.delete(document)
        row.revision += 1  # the build input set changed: stale expected_kb_revision must fail, not drift
        session.add(
            _audit(
                principal,
                "rag.kb.document.remove",
                f"ragkb:{row.kb_id}",
                "removed",
                {"kb_doc_id": str(kb_doc_id), "filename": filename, "revision": row.revision},
            )
        )
        await session.commit()
        return {"kb_id": row.kb_id, "kb_doc_id": str(kb_doc_id), "removed": True, "revision": row.revision}


# ---- wizard step 2: stateless chunking preview (same implementation path as index build) ----


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chunking: kb.ChunkingConfig | None = None
    document_ids: list[str] | None = Field(default=None, max_length=KB_MAX_DOCUMENTS)
    limit: int = Field(default=8, ge=1, le=20)


@router.post("/kbs/{kb_id}/chunking/preview")
async def preview(kb_id: UUID, body: Preview, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await authorized_kb(session, principal, str(kb_id))
        documents = await load_documents(session, row.kb_id)
        if body.document_ids is not None:
            wanted = set(body.document_ids)
            documents = [document for document in documents if document.kb_doc_id in wanted]
            if len(documents) != len(wanted):
                raise HTTPException(404, "knowledge base document unavailable")
        chunking = body.chunking or kb.ChunkingConfig.model_validate(row.chunking)
        try:
            inventory = chunk_inventory(documents, chunking)
        except KbError as exc:
            raise HTTPException(409, f"{exc.code}: {exc}") from exc
        chunks = [chunk.model_dump() for chunk in inventory]
        return {
            "schema": "kb-chunking-preview-v1",
            "kb_id": row.kb_id,
            "chunking": chunking.model_dump(),
            "chunking_version": chunking_version_of(chunking.model_dump()),
            "stateless": True,
            "total_chunks": len(chunks),
            "document_count": len(documents),
            "items": chunks[: body.limit],
        }


# ---- wizard step 4 (model choice): locked embedding catalog ----


@router.get("/embedding-models")
async def embedding_models(principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    from runtime.rag import neural_index, vectors

    items: list[dict[str, Any]] = [
        {
            "id": EMBEDDING_SYNTHETIC,
            "kind": "synthetic-feature-hash",
            "model": vectors.MODEL,
            "dimensions": vectors.DIMENSIONS,
            "available": True,
            "note": "deterministic signed feature hashing; numeric baseline, not a pretrained semantic embedding",
        }
    ]
    neural: dict[str, Any] = {
        "id": EMBEDDING_NEURAL,
        "kind": "local-pretrained-onnx",
        "available": False,
        "note": "locked local ONNX catalog",
    }
    try:
        catalog = neural_index.catalog()
        neural.update(
            available=bool(catalog.get("available")),
            dimensions=catalog["embedding"]["dimensions"],
            models=neural_index.model_binding(catalog),
            revision=catalog["embedding"]["revision"],
        )
    except Exception as exc:  # unavailable profile is a visible reason, never a silent downgrade
        neural["note"] = f"local pretrained profile unavailable: {getattr(exc, 'code', exc)}"
    items.append(neural)
    return {"protocol": "kb-embedding-models-v1", "items": items}


# ---- index versions: build (explicit confirm), list, readback, rollback ----


class BuildVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    chunking: kb.ChunkingConfig | None = None
    embedding_source: Literal[EMBEDDING_SYNTHETIC, EMBEDDING_NEURAL] = EMBEDDING_SYNTHETIC
    neural_models: dict[str, Any] | None = None
    document_ids: list[str] | None = Field(default=None, max_length=KB_MAX_DOCUMENTS)
    expected_kb_revision: int = Field(ge=1, strict=True)
    confirm: Literal[True]

    @field_validator("confirm", mode="before")
    @classmethod
    def explicit_confirm(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("explicit confirmation required before building an index version")
        return True


def _version_view(version: RagKbIndexVersion) -> dict[str, Any]:
    return {
        "kb_id": version.kb_id,
        "version": version.version,
        "status": version.status,
        "chunking": version.chunking,
        "chunking_version": version.chunking_version,
        "embedding": version.embedding,
        "document_count": len(version.documents),
        "chunk_count": len(version.chunks),
        "index_digest": version.index_digest,
        "reason": version.reason,
        "owner": version.owner,
        "created_at": version.created_at.isoformat(),
    }


@router.post("/kbs/{kb_id}/index-versions", status_code=201)
async def build_version(kb_id: UUID, body: BuildVersion, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """Build the NEXT immutable version. Existing version rows are never modified (only their
    status may transition to retired as the active pointer moves forward; audited below)."""
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await owned_kb(session, principal, str(kb_id))
        if row.revision != body.expected_kb_revision:
            raise HTTPException(409, "knowledge base changed; reload and retry")
        documents = await load_documents(session, row.kb_id)
        if body.document_ids is not None:
            wanted = set(body.document_ids)
            documents = [document for document in documents if document.kb_doc_id in wanted]
            if len(documents) != len(wanted):
                raise HTTPException(404, "knowledge base document unavailable")
        chunking = body.chunking or kb.ChunkingConfig.model_validate(row.chunking)
        previous = list((await session.scalars(select(RagKbIndexVersion).where(RagKbIndexVersion.kb_id == row.kb_id))).all())
        if body.embedding_source == EMBEDDING_NEURAL and body.neural_models is None:
            raise HTTPException(422, "neural embedding choice requires the locked manifest digests")
        try:
            built = build_version_index(row.kb_id, documents, chunking, body.embedding_source, body.neural_models)
        except KbError as exc:
            raise HTTPException(409, f"{exc.code}: {exc}") from exc
        version_number = (max((item.version for item in previous), default=0)) + 1
        version = RagKbIndexVersion(
            kb_id=row.kb_id,
            version=version_number,
            tenant_id=principal.tenant_id,
            owner=principal.subject,
            status="active",
            chunking=built.chunking,
            chunking_version=built.chunking_version,
            embedding=built.embedding,
            documents=built.documents,
            chunks=built.chunks,
            index_digest=built.index_digest,
            vector_index=built.vector_index,
            neural_index=built.neural_index,
            reason=f"build v{version_number}: {built.chunking_version} + {body.embedding_source}"
            + (f" (subset {len(documents)} docs)" if body.document_ids is not None else ""),
        )
        session.add(version)
        retired: list[int] = []
        for item in previous:
            if item.status == "active":
                item.status = "retired"
                retired.append(item.version)
        row.active_version = version_number
        row.revision += 1
        session.add(
            _audit(
                principal,
                "rag.kb.index.build",
                f"ragkb:{row.kb_id}@{version_number}",
                "indexed",
                {
                    "index_digest": built.index_digest,
                    "chunking_version": built.chunking_version,
                    "embedding": built.embedding,
                    "chunk_count": len(built.chunks),
                    "document_count": len(documents),
                    "retired": retired,
                    "confirm": True,
                },
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise HTTPException(409, "knowledge base index version concurrent request conflict") from None
        return _version_view(version)


@router.get("/kbs/{kb_id}/index-versions")
async def list_versions(kb_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        row = await authorized_kb(session, principal, str(kb_id))
        versions = list(
            (
                await session.scalars(
                    select(RagKbIndexVersion).where(RagKbIndexVersion.kb_id == row.kb_id).order_by(RagKbIndexVersion.version.desc())
                )
            ).all()
        )
        return {"kb_id": row.kb_id, "active_version": row.active_version, "items": [_version_view(version) for version in versions]}


@router.get("/kbs/{kb_id}/index-versions/{version}")
async def version_detail(kb_id: UUID, version: int, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        row = await authorized_kb(session, principal, str(kb_id))
        item = await load_version(session, row.kb_id, version)
        # QR03: verify against THIS version's frozen member set/order, never the whole library.
        verify_version(item, await version_members(session, item))
        return {**_version_view(item), "documents": item.documents, "chunks": item.chunks}


@router.post("/kbs/{kb_id}/index-versions/{version}/rollback")
async def rollback_version(kb_id: UUID, version: int, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """True version rollback (RB01 semantics): pointer + authoritative status transition + audit.

    The target's payload/digest are never rebuilt; every currently-active other version
    moves to retired. Roll-forward to a retired version is allowed and is the same
    explicit transition. Incomplete/unverifiable targets are rejected with a readable cause.
    """
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await owned_kb(session, principal, str(kb_id))
        target = await load_version(session, row.kb_id, version)
        verify_version(target, await version_members(session, target))  # completeness precheck before any transition
        versions = list((await session.scalars(select(RagKbIndexVersion).where(RagKbIndexVersion.kb_id == row.kb_id))).all())
        before = {item.version: item.status for item in versions}
        retired: list[int] = []
        for item in versions:
            if item.version != version and item.status == "active":
                item.status = "retired"
                retired.append(item.version)
        if target.status != "active":
            target.status = "active"
        row.active_version = version
        after = {item.version: item.status for item in versions}
        session.add(
            _audit(
                principal,
                "rag.kb.index.rollback",
                f"ragkb:{row.kb_id}@{version}",
                "rolled_back",
                {
                    "target_version": version,
                    "index_digest": target.index_digest,
                    "digest_unchanged": True,
                    "retired": sorted(retired),
                    "before": before,
                    "after": after,
                },
            )
        )
        await session.commit()
        return {"kb_id": row.kb_id, "active_version": version, "retired": sorted(retired), "index_digest": target.index_digest}


# ---- async reindex job queue (F4): enqueue -> worker -> immutable next version ----
# 既有 POST /kbs/{kb_id}/index-versions 保持同步语义不变；本组端点只是把同一份配置异步化：
# 入队（409 reindex_in_progress）、列表（最新在前）、单条查询（跨租户 404）。


class EnqueueReindex(BaseModel):
    """入队请求：与建索引版本相同的配置字段（chunking / embedding_source / neural_models / document_ids /
    expected_kb_revision / request_id）；``confirm`` 与同步端点一致，要求显式确认。"""

    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    chunking: kb.ChunkingConfig | None = None
    embedding_source: Literal[EMBEDDING_SYNTHETIC, EMBEDDING_NEURAL] = EMBEDDING_SYNTHETIC
    neural_models: dict[str, Any] | None = None
    document_ids: list[str] | None = Field(default=None, max_length=KB_MAX_DOCUMENTS)
    expected_kb_revision: int = Field(ge=1, strict=True)
    confirm: Literal[True]

    @field_validator("confirm", mode="before")
    @classmethod
    def explicit_confirm(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("explicit confirmation required before queueing a reindex job")
        return True


def _reindex_conflict(exc: KbError) -> HTTPException:
    """稳定小写码放进 detail（如 ``reindex_in_progress``），大写码放 ``X-KB-Code`` 头。"""
    code = exc.code
    snake = code.lower().removeprefix("kb_")
    return HTTPException(409, f"{snake}: {exc}", headers={"X-KB-Code": code})


@router.post("/kbs/{kb_id}/reindex-jobs", status_code=202)
async def enqueue_reindex_job(
    kb_id: UUID, body: EnqueueReindex, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    """入队一条异步重索引任务（202 Accepted；任务真正执行由 worker 完成）。

    权限与同步建版本一致（owner）；同一 KB 已有 queued/running → 409 ``reindex_in_progress``
    （数据库唯一约束兜底并发入队）；同一 request_id 逐字重放返回原任务（幂等）。
    """
    from runtime.rag import kb_reindex

    current_human(principal)
    async with db.SessionLocal() as session:
        row = await owned_kb(session, principal, str(kb_id))
        if row.revision != body.expected_kb_revision:
            raise HTTPException(409, "knowledge base changed; reload and retry")
        if body.embedding_source == EMBEDDING_NEURAL and body.neural_models is None:
            raise HTTPException(422, "neural embedding choice requires the locked manifest digests")
        documents = await load_documents(session, row.kb_id)
        if body.document_ids is not None:
            wanted = set(body.document_ids)
            if not wanted.issubset({document.kb_doc_id for document in documents}):
                raise HTTPException(404, "knowledge base document unavailable")
        chunking = (body.chunking or kb.ChunkingConfig.model_validate(row.chunking)).model_dump()
        digest = kb_reindex.request_digest(
            body.model_dump(mode="json") | {"kb_id": row.kb_id, "tenant_id": principal.tenant_id, "subject": principal.subject}
        )
        try:
            job, replay = await kb_reindex.enqueue(
                session,
                principal,
                row,
                request_id=str(body.request_id),
                chunking=chunking,
                embedding_model=body.embedding_source,
                neural_models=body.neural_models,
                document_ids=body.document_ids,
                expected_kb_revision=body.expected_kb_revision,
                digest=digest,
            )
        except KbError as exc:
            raise _reindex_conflict(exc) from exc
        if not replay:
            session.add(
                _audit(
                    principal,
                    "rag.kb.reindex.enqueue",
                    f"ragkb:{row.kb_id}",
                    "queued",
                    {
                        "job_id": job.id,
                        "from_version": job.from_version,
                        "embedding_model": job.embedding_model,
                        "chunking_version": chunking_version_of(chunking),
                        "document_count": len(body.document_ids) if body.document_ids is not None else len(documents),
                    },
                )
            )
        await session.commit()  # 任务行与入队审计同一事务提交（flush 已做过唯一约束判定）
        return kb_reindex.job_view(job) | {"replayed": replay}


@router.get("/kbs/{kb_id}/reindex-jobs")
async def list_reindex_jobs(kb_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """某 KB 的重索引任务，最新在前（授权主体可读，与既有 KB 列表一致）。"""
    from runtime.rag import kb_reindex

    async with db.SessionLocal() as session:
        row = await authorized_kb(session, principal, str(kb_id))
        rows = list(
            (
                await session.scalars(
                    select(kb_reindex.KbReindexJob)
                    .where(kb_reindex.KbReindexJob.kb_id == row.kb_id)
                    .order_by(kb_reindex.KbReindexJob.created_at.desc(), kb_reindex.KbReindexJob.id.desc())
                    .limit(50)
                )
            ).all()
        )
        return {"kb_id": row.kb_id, "items": [kb_reindex.job_view(job) for job in rows]}


@router.get("/reindex-jobs/{job_id}")
async def reindex_job_detail(job_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """单条任务：跨租户或不可见 KB 一律 404（不泄露存在性）。"""
    from runtime.rag import kb_reindex

    async with db.SessionLocal() as session:
        job = await session.get(kb_reindex.KbReindexJob, str(job_id), populate_existing=True)
        if job is None or job.tenant_id != principal.tenant_id:
            raise HTTPException(404, "knowledge base reindex job unavailable")
        await authorized_kb(session, principal, job.kb_id)
        return kb_reindex.job_view(job)


# ---- recall workbench ----


@router.post("/kbs/{kb_id}/recall")
async def recall(kb_id: UUID, body: kb.RecallRequest, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        row = await authorized_kb(session, principal, str(kb_id))
        version = body.version or row.active_version
        if version is None:
            raise HTTPException(409, "knowledge base has no index version yet; build one first")
        item = await load_version(session, row.kb_id, version)
        verify_version(item, await version_members(session, item))
        try:
            return kb_recall(item, body)
        except KbError as exc:
            raise HTTPException(409, f"{exc.code}: {exc}") from exc


@router.post("/kbs/{kb_id}/recall-compare")
async def recall_compare(kb_id: UUID, body: kb.CompareRequest, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """A/B 对比：同一 query、两套参数（可跨索引版本），并排返回真实召回结果与集合差异。

    两侧各自走与单次召回完全相同的路径（ACL → 版本快照校验 → 确定性重算），
    差异只做集合/位次比较，不重算分数；同版本时显式标注 same_version 与 same_params。
    """
    async with db.SessionLocal() as session:
        row = await authorized_kb(session, principal, str(kb_id))
        cache: dict[int, Any] = {}

        async def version_payload(requested: int | None) -> Any:
            version = requested or row.active_version
            if version is None:
                raise HTTPException(409, "knowledge base has no index version yet; build one first")
            if version in cache:
                return cache[version]
            item = await load_version(session, row.kb_id, version)
            verify_version(item, await version_members(session, item))
            cache[version] = item
            return item

        left_item = await version_payload(body.left.version)
        right_item = await version_payload(body.right.version)
        try:
            left = kb.recall(left_item, kb.recall_request_of(body.query, body.left))
            right = kb.recall(right_item, kb.recall_request_of(body.query, body.right))
        except KbError as exc:
            raise HTTPException(409, f"{exc.code}: {exc}") from exc
        same_version = left["version"] == right["version"]
        same_params = (
            body.left.mode == body.right.mode
            and body.left.k == body.right.k
            and body.left.threshold == body.right.threshold
            and body.left.rrf_k == body.right.rrf_k
        )
        return {
            "schema": "local-synthetic-kb-recall-compare-v1",
            "kb_id": row.kb_id,
            "query_sha256": left["query_sha256"],
            "left": left,
            "right": right,
            "diff": kb.recall_diff(left, right),
            "same_version": same_version,
            "same_params": same_params,
            "note": "same_version=true 表示两侧命中同一不可变索引版本；否则为跨版本对比（各自 digest 见 left/right）。",
        }


# ---- EvalSet: save -> freeze (materialize into the existing dataset mechanism) -> one-click regression ----


class ExpectedHit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kb_doc_id: str
    ordinal: int = Field(ge=0)
    chunk_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    text: str = Field(min_length=1, max_length=2048)


class EvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(min_length=1, max_length=2000)
    expected: ExpectedHit


class CreateEvalSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    name: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=64)
    kb_version: int = Field(ge=1)
    cases: list[EvalCase] = Field(min_length=1, max_length=50)


class EditEvalSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_revision: int = Field(ge=1, strict=True)
    name: str = Field(min_length=1, max_length=128)
    cases: list[EvalCase] = Field(min_length=1, max_length=50)


def _evalset_view(evalset: RagKbEvalSet) -> dict[str, Any]:
    return {
        "evalset_id": evalset.evalset_id,
        "kb_id": evalset.kb_id,
        "agent_id": evalset.agent_id,
        "name": evalset.name,
        "kb_version": evalset.kb_version,
        "state": evalset.state,
        "revision": evalset.revision,
        "case_count": len(evalset.frozen_cases or evalset.cases or []),
        "evalset_digest": evalset.evalset_digest,
        "dataset_id": evalset.dataset_id,
        "created_at": evalset.created_at.isoformat(),
    }


def _materialize_case(evalset_id: str, version_row: RagKbIndexVersion, case: EvalCase) -> dict[str, Any]:
    """Validate the expected hit verbatim against THIS version's frozen chunks, then map to
    the existing frozen-case shape (extra ``kb_evalset`` binding key; unknown keys are
    ignored by the existing evaluator, policy/evaluator unchanged — Q3)."""
    expected_chunk = next(
        (
            chunk
            for chunk in version_row.chunks
            if chunk["kb_doc_id"] == case.expected.kb_doc_id and chunk["ordinal"] == case.expected.ordinal
        ),
        None,
    )
    if expected_chunk is None or expected_chunk["sha256"] != case.expected.chunk_sha256 or expected_chunk["text"] != case.expected.text:
        raise HTTPException(409, "expected hit must quote one chunk of the bound index version verbatim")
    return {
        "case_id": str(uuid4()),
        "input": case.query,
        "expected_output": case.expected.text,
        "kb_evalset": {
            "schema": kb.EVALSET_SCHEMA,
            "evalset_id": evalset_id,
            "kb_id": version_row.kb_id,
            "kb_version": version_row.version,
            "index_digest": version_row.index_digest,
            "expected": [
                {"kb_doc_id": case.expected.kb_doc_id, "ordinal": case.expected.ordinal, "chunk_sha256": case.expected.chunk_sha256}
            ],
        },
    }


@router.post("/kbs/{kb_id}/evalsets", status_code=201)
async def create_evalset(kb_id: UUID, body: CreateEvalSet, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    async with db.SessionLocal() as session:
        row = await owned_kb(session, principal, str(kb_id))
        version_row = await load_version(session, row.kb_id, body.kb_version)
        evalset = RagKbEvalSet(
            evalset_id=str(uuid4()),
            kb_id=row.kb_id,
            tenant_id=principal.tenant_id,
            owner=principal.subject,
            agent_id=body.agent_id,
            name=body.name,
            kb_version=body.kb_version,
            state="draft",
            revision=1,
            cases=[case.model_dump(mode="json") for case in body.cases],
        )
        for case in body.cases:
            _materialize_case(evalset.evalset_id, version_row, case)  # validate even in draft: no fake expectations
        session.add(evalset)
        session.add(
            _audit(
                principal,
                "rag.kb.evalset.create",
                f"ragkb:{row.kb_id}",
                "created",
                {"evalset_id": evalset.evalset_id, "kb_version": body.kb_version},
            )
        )
        await session.commit()
        return _evalset_view(evalset)


@router.put("/evalsets/{evalset_id}")
async def edit_evalset(evalset_id: UUID, body: EditEvalSet, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    async with db.SessionLocal() as session:
        evalset = await _owned_evalset(session, principal, str(evalset_id))
        if evalset.state != "draft":
            raise HTTPException(409, "frozen eval sets are immutable; create a new eval set instead")
        if evalset.revision != body.expected_revision:
            raise HTTPException(409, "eval set changed; reload and retry")
        version_row = await load_version(session, evalset.kb_id, evalset.kb_version)
        for case in body.cases:
            _materialize_case(evalset.evalset_id, version_row, case)
        evalset.name = body.name
        evalset.cases = [case.model_dump(mode="json") for case in body.cases]
        evalset.revision += 1
        session.add(
            _audit(
                principal,
                "rag.kb.evalset.edit",
                f"ragkb:{evalset.kb_id}",
                "updated",
                {"evalset_id": evalset.evalset_id, "revision": evalset.revision},
            )
        )
        await session.commit()
        return _evalset_view(evalset)


class FreezeEvalSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_revision: int = Field(ge=1, strict=True)


def _operation_id(principal: Principal, action: str, request_id: str) -> str:
    return kb._sha(kb.canonical(["kb-evalset-operation-v1", principal.tenant_id, principal.subject, action, request_id]))[:64]


@router.post("/evalsets/{evalset_id}/freeze")
async def freeze_evalset(evalset_id: UUID, body: FreezeEvalSet, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """Freeze with the existing discipline (CAS revision + request idempotency + digest), then
    materialize frozen cases into a real QualityDataset row so POST /v1/quality/regressions
    consumes them through the unchanged existing chain (Q3)."""
    from runtime.quality import datasets

    current_human(principal)
    async with db.SessionLocal() as session:
        evalset = await _owned_evalset(session, principal, str(evalset_id))
        operation = await session.get(RagKbEvalSetOperation, _operation_id(principal, "freeze", str(body.request_id)))
        if operation is not None:
            if operation.request_digest != kb.canonical(body.model_dump(mode="json") | {"evalset_id": str(evalset_id)}):
                raise HTTPException(409, "eval set freeze request binding mismatch")
            return operation.result
        if evalset.state != "draft" or evalset.revision != body.expected_revision:
            raise HTTPException(409, "eval set changed or already frozen; reload and retry")
        version_row = await load_version(session, evalset.kb_id, evalset.kb_version)
        frozen = [_materialize_case(evalset.evalset_id, version_row, EvalCase.model_validate(case)) for case in evalset.cases]
        evalset_digest = kb._sha(
            kb.canonical(
                {
                    "schema": kb.EVALSET_SCHEMA,
                    "evalset_id": evalset.evalset_id,
                    "kb_id": evalset.kb_id,
                    "kb_version": evalset.kb_version,
                    "index_digest": version_row.index_digest,
                    "agent_id": evalset.agent_id,
                    "cases": frozen,
                }
            )
        )
        dataset = datasets.QualityDataset(
            dataset_id=str(uuid4()),
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            agent_id=evalset.agent_id,
            name=evalset.name,
            state="frozen",
            revision=1,
            capture_ids=[],
            frozen_cases=frozen,
            dataset_digest=None,
        )
        dataset.dataset_digest = datasets.frozen_digest(dataset, frozen)
        session.add(dataset)
        evalset.state = "frozen"
        evalset.revision += 1
        evalset.frozen_cases = frozen
        evalset.evalset_digest = evalset_digest
        evalset.dataset_id = dataset.dataset_id
        result = _evalset_view(evalset)
        session.add(
            RagKbEvalSetOperation(
                id=_operation_id(principal, "freeze", str(body.request_id)),
                tenant_id=principal.tenant_id,
                owner=principal.subject,
                action="freeze",
                request_id=str(body.request_id),
                request_digest=kb.canonical(body.model_dump(mode="json") | {"evalset_id": str(evalset_id)}),
                result=result,
            )
        )
        session.add(
            _audit(
                principal,
                "rag.kb.evalset.freeze",
                f"ragkb:{evalset.kb_id}",
                "frozen",
                {
                    "evalset_id": evalset.evalset_id,
                    "evalset_digest": evalset_digest,
                    "dataset_id": dataset.dataset_id,
                    "kb_version": evalset.kb_version,
                    "index_digest": version_row.index_digest,
                    "case_count": len(frozen),
                },
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise HTTPException(409, "eval set freeze concurrent request conflict") from None
        return result


class StartRegression(BaseModel):
    """Mirrors quality_regressions.Start exactly (dataset binding is internal); policy unchanged."""

    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    agent_version: str = Field(min_length=1, max_length=32)
    expected_config_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    consent: Literal[True]

    @field_validator("consent", mode="before")
    @classmethod
    def explicit_consent(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("explicit consent required")
        return True


@router.post("/evalsets/{evalset_id}/regressions")
async def start_regression(evalset_id: UUID, body: StartRegression, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """One-click run THROUGH the existing quality regression handler (same function, same policy)."""
    from runtime.api import quality_regressions

    current_human(principal)
    async with db.SessionLocal() as session:
        evalset = await _owned_evalset(session, principal, str(evalset_id))
        if evalset.state != "frozen" or not evalset.dataset_id or not evalset.frozen_cases:
            raise HTTPException(409, "a frozen eval set is required before running the quality regression")
        start = quality_regressions.Start(
            request_id=body.request_id,
            dataset_id=UUID(evalset.dataset_id),
            agent_id=evalset.agent_id,
            agent_version=body.agent_version,
            expected_config_digest=body.expected_config_digest,
            consent=True,
        )
    return await quality_regressions.start(start, principal)


async def _owned_evalset(session, principal: Principal, evalset_id: str) -> RagKbEvalSet:
    current_human(principal)
    row = await session.get(RagKbEvalSet, evalset_id, populate_existing=True)
    if row is None or row.tenant_id != principal.tenant_id or row.owner != principal.subject:
        raise HTTPException(404, "knowledge base eval set unavailable")
    return row


# ---- D8: mount contract, single-source validate, Builder match ----


@router.get("/kbs/{kb_id}/mount-contract")
async def contract(
    kb_id: UUID, version: int | None = Query(default=None), principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        row = await authorized_kb(session, principal, str(kb_id))
        version_row = await load_version(session, row.kb_id, version or row.active_version or 1)
        return mount_contract(version_row)


class ValidateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: dict[str, Any]
    agent: kb.AgentSnapshotPayload | None = None


async def _snapshot_or_reject(
    session: Any, principal: Principal, body: kb.AgentSnapshotPayload | None
) -> kb.AgentSnapshot:
    """Resolve the authoritative snapshot through the shared fail-closed resolver (R-4/R-5).

    ``kb.require_agent_snapshot`` rejects a missing snapshot with ``KB_AGENT_SNAPSHOT_REQUIRED``
    instead of letting the request body speak for the agent. Snapshot shape/forgery codes keep
    their own stable identifiers.
    """
    if body is None:
        return await kb.require_agent_snapshot(session, principal)
    return await kb.require_agent_snapshot(
        session, principal, body.agent_id, body.version, pending_config=body.config
    )


@router.post("/validate")
async def validate(body: ValidateBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """Save-preflight authority for KB mounts. Every rejection writes one denial audit row
    (stable KB_* code + binding digest, C-SEL-12 semantics) before failing closed.

    QR01 (R-4/R-7): risk and retrieval budget are read ONLY from the agent version snapshot
    being saved (``agent.config``); a missing or hollow snapshot is rejected with
    ``KB_AGENT_SNAPSHOT_REQUIRED`` rather than falling back to the request body, and a declared
    agent binding must resolve. Defaults (public + ["echo"]) apply only *inside* a valid
    snapshot, as B3's P3' requires.
    """
    async with db.SessionLocal() as session:
        try:
            snapshot = await _snapshot_or_reject(session, principal, body.agent)
            result = await validate_reference(session, principal, body.config, agent=snapshot)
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
        return result


@router.get("/match")
async def match(
    agent_id: str = Query(min_length=1, max_length=64),
    agent_version: str = Query(min_length=1, max_length=32),
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    """Builder step-3 data plane: per-KB ✅/❌ from the SAME validate path as save preflight (Q5).

    Metadata (id/name) is tenant-visible; content access and mountability are decided by
    validate_reference per KB, producing the frozen reason codes plus fix hints. The agent
    snapshot comes from ``kb.agent_snapshot`` — the same resolver the save preflight uses
    (QR01), so the two gates cannot drift apart again.
    """
    current_human(principal)
    async with db.SessionLocal() as session:
        agent = await kb.agent_snapshot(session, principal, agent_id, agent_version)
        if agent is None:
            raise HTTPException(404, "agent version unavailable")
        kbs = list(
            (
                await session.scalars(
                    select(RagKb).where(RagKb.tenant_id == principal.tenant_id).order_by(RagKb.created_at.desc()).limit(50)
                )
            ).all()
        )
        items = []
        for row in kbs:
            version_row = row.active_version
            item: dict[str, Any] = {"kb_id": row.kb_id, "name": row.name, "active_version": version_row}
            if version_row is None:
                item.update({"mountable": False, "reason_code": "KB_INDEX_NOT_READY", "reason": kb.MATCH_HINTS["KB_INDEX_NOT_READY"]})
                items.append(item)
                continue
            try:
                current = await load_version(session, row.kb_id, version_row)
                reference = kb.KbReference(kb_id=row.kb_id, version=version_row, index_digest=current.index_digest)
                result = await validate_reference(session, principal, reference.config(), agent=agent)
            except HTTPException as exc:
                # R-6: never disguise a codeless rejection as "unauthorized". Every rejection
                # path in version_members/verify_version/load_version carries a stable code;
                # the neutral fallback only covers unforeseen sites and keeps them honest.
                code = (exc.headers or {}).get("X-KB-Code", "KB_REJECTED")
                item.update({"mountable": False, "reason_code": code, "reason": kb.MATCH_HINTS.get(code, code)})
            else:
                item.update(
                    {
                        "mountable": True,
                        "version_fingerprint": current.index_digest,
                        "contract": result["contract"],
                        "reference": result["reference"],
                    }
                )
            items.append(item)
        return {
            "protocol": "kb-match-v1",
            "agent_id": agent_id,
            "agent_version": agent_version,
            "items": items,
            "decision_source": "rag.kb.validate",
        }
