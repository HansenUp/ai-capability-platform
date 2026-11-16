"""R-KB knowledge-base domain: parameterized chunking, immutable index versions, real recall, D8 contract.

New independent domain (Q1 ruling): the legacy single-document objects
(``runtime.rag.models.RagDocument``) are neither read, wrapped nor rewritten here;
KB documents live in their own tables so RAG08 evidence stays byte-reproducible.

Honesty notes (frozen in docs/status/rag-factory-criteria-b3-20261112.json):
- The synthetic vector path reuses ``runtime.rag.vectors`` feature hashing: a
  deterministic numeric baseline, not a pretrained semantic embedding.
- Neural versions require the locked local ONNX catalog (``docs/models/rag-neural-models.json``)
  and refuse (never silently downgrade) when unavailable.
- Scoring stages reuse the existing ``runtime.rag.ranking`` implementations so KB
  recall and the legacy pipeline stay consistent by construction.
- Context budget authority (Q6): ``runtime/context/budget.py`` BLOCK_ORDER (six blocks).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, NoReturn

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from runtime.api.auth import Principal
from runtime.context.budget import DEFAULT_BUDGET_200K, estimate_tokens
from runtime.rag.ingestion import current_human
from runtime.state import db
from runtime.state.db import Base, UTCDateTime

# ---- frozen bounds (criteria "other_risks": explicit size/time failure exits) ----
KB_MAX_DOCUMENTS = 8
KB_MAX_DOC_BYTES = 65536  # same bound as the legacy single-document chain
KB_MAX_CHUNKS = 512  # synthetic feature-hash versions
KB_NEURAL_MAX_CHUNKS = 64  # local ONNX CPU inference bound for KB versions
CHUNK_SIZE_MIN, CHUNK_SIZE_MAX = 128, 1024
RECALL_K_MAX = 8  # Q4: adjustable workbench k; the legacy chain keeps top_k=3 untouched
DEFAULT_TOP_K = 3

CHUNKING_SCHEMA = "kb-chunking-v2"
EMBEDDING_SYNTHETIC = "synthetic-feature-hash256"
EMBEDDING_NEURAL = "local-pretrained-minilm384"
INDEX_PROTOCOL = "local-synthetic-kb-index-v1"
VECTOR_PROTOCOL = "synthetic-kb-vector-index-v1"
NEURAL_PROTOCOL = "pretrained-kb-vector-index-v1"
SEARCH_SCHEMA = "local-synthetic-kb-search-v1"
CONTRACT_PROTOCOL = "kb-mount-contract-v1"
EVALSET_SCHEMA = "kb-evalset-v1"
ALGORITHM_KEYWORD = "unicode-keyword-overlap-v1"  # same identifier family as the legacy keyword path
ALGORITHM_RULE = "bm25-cosine-rrf-rerank-v1"  # rule rerank family (legacy pipeline identifier)
ALGORITHM_NEURAL = "pretrained-onnx-cosine-rrf-neural-rerank-v1"
RETRIEVAL_PARTITION = "retrieval"
RETRIEVAL_DEFAULT_BUDGET = DEFAULT_BUDGET_200K[RETRIEVAL_PARTITION]


class KbError(ValueError):
    """Stable-code domain error; the API layer maps it to 4xx keeping the code visible."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_of(text: str) -> str:
    """Public alias for the domain hash used in fingerprints and bindings."""
    return _sha(text)


class ChunkingConfig(BaseModel):
    """KB-level chunking parameters; new combinations derive their own version string (Q2)."""

    model_config = ConfigDict(extra="forbid", strict=True)
    strategy: Literal["char-fixed", "paragraph"] = "char-fixed"
    size: int = Field(default=512, ge=CHUNK_SIZE_MIN, le=CHUNK_SIZE_MAX)
    overlap: int = Field(default=64, ge=0, le=CHUNK_SIZE_MAX // 2)

    @model_validator(mode="after")
    def overlap_below_size(self) -> ChunkingConfig:
        if self.overlap >= self.size:
            raise ValueError("overlap must be smaller than size")
        return self


def chunking_version_of(chunking: dict[str, Any]) -> str:
    """Derived chunking identifier, e.g. ``kb-chunking-v2-char512-ov64`` / ``kb-chunking-v2-paragraph768-ov0``.

    The legacy ``PARSER_VERSION`` stays hardcoded for old documents; every new
    parameter combination gets a distinguishable identifier (Q2).
    """
    return f"{CHUNKING_SCHEMA}-{chunking['strategy']}{chunking['size']}-ov{chunking['overlap']}"


class Chunk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kb_doc_id: str
    filename: str
    ordinal: int
    start: int
    end: int
    text: str
    sha256: str


_BLANK_LINE = re.compile(r"\n[ \t]*\n")


def _fixed_windows(content: str, start: int, end: int, size: int, overlap: int) -> list[tuple[int, int]]:
    step = size - overlap
    return [(position, min(position + size, end)) for position in range(start, end, step)]


def chunk_document(kb_doc_id: str, filename: str, content: str, chunking: ChunkingConfig) -> list[Chunk]:
    """Single implementation path for preview AND index building (Q2 / R-KB-02).

    ``char-fixed`` with size=512/overlap=64 reproduces the legacy window semantics
    (512-char windows stepping by 448) without reusing the legacy hardcoded function,
    so old documents keep their own parser identity.

    ``paragraph`` merges consecutive blank-line-separated paragraphs while the merged
    window stays within ``size`` (separators included, offsets exact); an oversized
    paragraph is split with the same fixed windows as char-fixed.
    """
    size, overlap = chunking.size, chunking.overlap
    spans: list[tuple[int, int]] = []
    if chunking.strategy == "char-fixed":
        spans = _fixed_windows(content, 0, len(content), size, overlap)
    else:
        bounds: list[tuple[int, int]] = []
        cursor = 0
        for match in _BLANK_LINE.finditer(content):
            bounds.append((cursor, match.start()))
            cursor = match.end()
        bounds.append((cursor, len(content)))
        for start, end in bounds:
            if end <= start:
                continue
            if end - start > size:
                spans.extend(_fixed_windows(content, start, end, size, overlap))
                continue
            # merge across the blank-line separator when the joined window still fits
            if spans and start - spans[-1][1] <= 4 and end - spans[-1][0] <= size and spans[-1][0] < start:
                spans[-1] = (spans[-1][0], end)
            else:
                spans.append((start, end))
    spans = [(start, end) for start, end in spans if end > start]
    if not spans and content:
        spans = [(0, min(size, len(content)))]
    return [
        Chunk(
            kb_doc_id=kb_doc_id,
            filename=filename,
            ordinal=ordinal,
            start=start,
            end=end,
            text=content[start:end],
            sha256=_sha(content[start:end]),
        )
        for ordinal, (start, end) in enumerate(spans)
    ]


def chunk_inventory(documents: list[Any], chunking: ChunkingConfig) -> list[Chunk]:
    """Ordered inventory across member documents (upload order, then ordinal)."""
    inventory: list[Chunk] = []
    for document in documents:
        inventory.extend(chunk_document(document.kb_doc_id, document.filename, document.content, chunking))
    if len(inventory) > KB_MAX_CHUNKS:
        raise KbError("KB_CHUNK_LIMIT", f"knowledge base exceeds the frozen bound of {KB_MAX_CHUNKS} chunks")
    return inventory


# ---- persistence models ----


class RagKb(Base):
    __tablename__ = "t_rag_kb"
    kb_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    owner: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(128))
    chunking: Mapped[dict[str, Any]] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    active_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    subjects: Mapped[list[str]] = mapped_column(JSON, default=list)
    groups: Mapped[list[str]] = mapped_column(JSON, default=list)
    roles: Mapped[list[str]] = mapped_column(JSON, default=list)
    request_id: Mapped[str] = mapped_column(String(36))
    request_digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))
    __table_args__ = (
        UniqueConstraint("tenant_id", "owner", "request_id", name="uq_rag_kb_request"),
        # 索引名与迁移 0024 一致（迁移是既成事实；ORM 侧显式命名避免自动命名漂移）
        Index("ix_t_rag_kb_tenant", "tenant_id"),
    )


class RagKbDocument(db.Base):
    __tablename__ = "t_rag_kb_document"
    kb_doc_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kb_id: Mapped[str] = mapped_column(String(36), ForeignKey("t_rag_kb.kb_id"))
    tenant_id: Mapped[str] = mapped_column(String(64))
    owner: Mapped[str] = mapped_column(String(128))
    filename: Mapped[str] = mapped_column(String(128))
    format: Mapped[str] = mapped_column(String(8))
    content: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    parse_status: Mapped[str] = mapped_column(String(16), default="parsed")
    request_id: Mapped[str] = mapped_column(String(36))
    request_digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))
    __table_args__ = (
        Index("ix_t_rag_kb_document_kb", "kb_id"),
        UniqueConstraint("kb_id", "filename", name="uq_rag_kb_document_filename"),
        UniqueConstraint("kb_id", "request_id", name="uq_rag_kb_document_request"),
    )


class RagKbIndexVersion(db.Base):
    """Immutable index version. Payload columns are write-once; only ``status`` may
    transition (active→retired / retired→active) through the RB01-style rollback path."""

    __tablename__ = "t_rag_kb_index_version"
    kb_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    owner: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="active")
    chunking: Mapped[dict[str, Any]] = mapped_column(JSON)
    chunking_version: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[dict[str, Any]] = mapped_column(JSON)
    documents: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    chunks: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    index_digest: Mapped[str] = mapped_column(String(64))
    vector_index: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    neural_index: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))


class RagKbEvalSet(db.Base):
    __tablename__ = "t_rag_kb_evalset"
    evalset_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kb_id: Mapped[str] = mapped_column(String(36), ForeignKey("t_rag_kb.kb_id"))
    tenant_id: Mapped[str] = mapped_column(String(64))
    owner: Mapped[str] = mapped_column(String(128))
    agent_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    kb_version: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16), default="draft")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    cases: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    frozen_cases: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    evalset_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dataset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))
    __table_args__ = (Index("ix_t_rag_kb_evalset_kb", "kb_id"),)


class RagKbEvalSetOperation(db.Base):
    __tablename__ = "t_rag_kb_evalset_operation"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    owner: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(16))
    request_id: Mapped[str] = mapped_column(String(36))
    request_digest: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "owner", "action", "request_id", name="uq_rag_kb_evalset_request"),)


# ---- authorization (mirrors the legacy document ACL semantics) ----


def kb_allowed(row: RagKb, principal: Principal) -> bool:
    return (
        row.tenant_id == principal.tenant_id
        and row.active
        and bool(principal.subject in row.subjects or principal.groups.intersection(row.groups) or principal.roles.intersection(row.roles))
    )


async def authorized_kb(session: AsyncSession, principal: Principal, kb_id: str) -> RagKb:
    current_human(principal)
    row = await session.get(RagKb, kb_id, populate_existing=True)
    if row is None or not kb_allowed(row, principal):
        raise HTTPException(404, "knowledge base unavailable")
    return row


async def owned_kb(session: AsyncSession, principal: Principal, kb_id: str) -> RagKb:
    row = await authorized_kb(session, principal, kb_id)
    if row.owner != principal.subject:
        raise HTTPException(404, "knowledge base unavailable")
    return row


async def load_documents(session: AsyncSession, kb_id: str) -> list[RagKbDocument]:
    return list(
        (
            await session.scalars(
                select(RagKbDocument).where(RagKbDocument.kb_id == kb_id).order_by(RagKbDocument.created_at, RagKbDocument.kb_doc_id)
            )
        ).all()
    )


async def load_version(session: AsyncSession, kb_id: str, version: int) -> RagKbIndexVersion:
    row = await session.get(RagKbIndexVersion, (kb_id, version), populate_existing=True)
    if row is None:
        # Stable code so callers such as /match never have to invent a reason for this 404 (R-6).
        raise HTTPException(
            404, "knowledge base index version unavailable", headers={"X-KB-Code": "KB_INDEX_NOT_READY"}
        )
    return row


def _integrity(code: str, message: str) -> HTTPException:
    """409 carrying a stable ``X-KB-Code`` so every caller (API/audit/match) keeps the cause."""
    return HTTPException(409, message, headers={"X-KB-Code": code})


async def referencing_versions(session: AsyncSession, kb_id: str, kb_doc_id: str) -> list[RagKbIndexVersion]:
    """Versions (active AND retired) whose frozen member snapshot contains ``kb_doc_id`` (QR04).

    Policy (a): an immutable version is reproducible only while every recorded member exists, so a
    referenced member must not be deleted. This lookup is the single authority for that decision
    (the delete endpoint and the reindex race guard both rely on the same frozen snapshots).
    """
    rows = list(
        (
            await session.scalars(
                select(RagKbIndexVersion)
                .where(RagKbIndexVersion.kb_id == kb_id)
                .order_by(RagKbIndexVersion.version)
            )
        ).all()
    )
    return [row for row in rows if any(snapshot.get("kb_doc_id") == kb_doc_id for snapshot in row.documents)]


async def version_members(session: AsyncSession, row: RagKbIndexVersion) -> list[RagKbDocument]:
    """Resolve a frozen version's member documents by ITS OWN snapshot set and order (QR03).

    An immutable version is defined by the members recorded in ``row.documents``: documents
    added to (or left over in) the library afterwards must never change or invalidate it.
    Completeness is NOT relaxed — a missing member is a stable 409 (``KB_MEMBER_MISSING``),
    never a silent subset, and the stored digest is never rebuilt to "repair" the version.
    """
    documents = await load_documents(session, row.kb_id)
    by_id = {document.kb_doc_id: document for document in documents}
    member_ids: list[str] = []
    for snapshot in row.documents:
        member_id = snapshot.get("kb_doc_id")
        if not isinstance(member_id, str):
            raise _integrity("KB_INTEGRITY_MISMATCH", "knowledge base index version member list is corrupted")
        member_ids.append(member_id)
    if not member_ids or len(set(member_ids)) != len(member_ids):
        raise _integrity("KB_INTEGRITY_MISMATCH", "knowledge base index version member list is corrupted")
    if any(member_id not in by_id for member_id in member_ids):
        raise _integrity("KB_MEMBER_MISSING", "knowledge base index version references removed documents")
    return [by_id[member_id] for member_id in member_ids]


# ---- immutable index version construction and verification ----


@dataclass(frozen=True)
class BuiltIndex:
    chunking: dict[str, Any]
    chunking_version: str
    embedding: dict[str, Any]
    documents: list[dict[str, Any]]
    chunks: list[dict[str, Any]]
    index_digest: str
    vector_index: dict[str, Any] | None
    neural_index: dict[str, Any] | None


def _documents_snapshot(documents: list[RagKbDocument]) -> list[dict[str, Any]]:
    return [
        {
            "kb_doc_id": document.kb_doc_id,
            "filename": document.filename,
            "content_sha256": document.content_sha256,
            "format": document.format,
        }
        for document in documents
    ]


def _fingerprint(
    kb_id: str, chunking: ChunkingConfig, documents: list[dict[str, Any]], chunks: list[dict[str, Any]], embedding: dict[str, Any]
) -> str:
    return _sha(
        canonical(
            {
                "protocol": INDEX_PROTOCOL,
                "kb_id": kb_id,
                "chunking": chunking.model_dump(),
                "documents": documents,
                "chunks": chunks,
                "embedding": embedding,
            }
        )
    )


def build_version_index(
    kb_id: str,
    documents: list[RagKbDocument],
    chunking: ChunkingConfig,
    embedding_choice: str,
    neural_binding: dict[str, Any] | None = None,
) -> BuiltIndex:
    """Deterministic immutable build; every input lands in the version fingerprint."""
    from runtime.rag import vectors

    if not documents:
        raise KbError("KB_EMPTY", "knowledge base requires at least one parsed document")
    inventory = chunk_inventory(documents, chunking)
    chunks = [chunk.model_dump() for chunk in inventory]
    documents_snapshot = _documents_snapshot(documents)

    if embedding_choice == EMBEDDING_SYNTHETIC:
        embedding = {"source": EMBEDDING_SYNTHETIC, "model": vectors.MODEL, "dimensions": vectors.DIMENSIONS}
        index_digest = _fingerprint(kb_id, chunking, documents_snapshot, chunks, embedding)
        vector_index = {
            "protocol": VECTOR_PROTOCOL,
            "embedding_model": vectors.MODEL,
            "dimensions": vectors.DIMENSIONS,
            "lexicon_digest": _sha(canonical(vectors.CONCEPT_ALIASES)),
            "kb_id": kb_id,
            "source_digest": index_digest,
            "chunks": [
                {
                    "chunk_id": f"{chunk['kb_doc_id']}:{chunk['ordinal']}",
                    "kb_doc_id": chunk["kb_doc_id"],
                    "ordinal": chunk["ordinal"],
                    "chunk_sha256": chunk["sha256"],
                    "vector": vectors.embed(chunk["text"]),
                }
                for chunk in chunks
            ],
        }
        return BuiltIndex(
            chunking.model_dump(),
            chunking_version_of(chunking.model_dump()),
            embedding,
            documents_snapshot,
            chunks,
            index_digest,
            vector_index,
            None,
        )

    # neural choice: locked local ONNX catalog binding; refuse when unavailable (never downgrade)
    from runtime.rag import neural_index

    neural_index.enabled()
    if not isinstance(neural_binding, dict) or set(neural_binding) != {"embedding_digest", "reranker_digest"}:
        raise KbError("KB_NEURAL_BINDING_INVALID", "neural embedding choice requires the locked manifest digests")
    if len(chunks) > KB_NEURAL_MAX_CHUNKS:
        raise KbError("KB_NEURAL_CHUNK_LIMIT", f"neural knowledge base versions are bounded to {KB_NEURAL_MAX_CHUNKS} chunks")
    catalog = neural_index.catalog()
    if neural_index.model_binding(catalog) != neural_binding:
        raise KbError("KB_NEURAL_BINDING_MISMATCH", "requested neural manifests differ from the locked catalog")
    embedding = {"source": EMBEDDING_NEURAL, "models": neural_binding, "dimensions": catalog["embedding"]["dimensions"]}
    index_digest = _fingerprint(kb_id, chunking, documents_snapshot, chunks, embedding)
    from runtime.rag import neural_models

    try:
        embedded = neural_models.embed_texts([chunk["text"] for chunk in chunks])
    except neural_models.NeuralModelError as exc:
        raise KbError(exc.code, "local neural embedding inference failed") from exc
    neural_payload = {
        "protocol": NEURAL_PROTOCOL,
        "kb_id": kb_id,
        "source_digest": index_digest,
        "models": neural_binding,
        "model_manifests": catalog,
        "chunks": [
            {
                "chunk_id": f"{chunk['kb_doc_id']}:{chunk['ordinal']}",
                "kb_doc_id": chunk["kb_doc_id"],
                "ordinal": chunk["ordinal"],
                "chunk_sha256": chunk["sha256"],
                "vector": vector,
            }
            for chunk, vector in zip(chunks, embedded, strict=True)
        ],
    }
    return BuiltIndex(
        chunking.model_dump(),
        chunking_version_of(chunking.model_dump()),
        embedding,
        documents_snapshot,
        chunks,
        index_digest,
        None,
        neural_payload,
    )


def verify_version(row: RagKbIndexVersion, documents: list[RagKbDocument]) -> None:
    """Recompute the whole version from immutable member content; any drift is a 409.

    ``documents`` must be the version's own member set (see ``version_members``): unrelated
    library documents are not part of an already-frozen version (QR03). Rejections keep a
    stable code so the denial trail distinguishes a removed member (``KB_MEMBER_MISSING``)
    from content/digest drift (``KB_CONTENT_DRIFT``) and from index-payload corruption
    (``KB_INTEGRITY_MISMATCH``). The stored digest is never recomputed to "repair" a version.
    """
    frozen_ids = [snapshot["kb_doc_id"] for snapshot in row.documents]
    current_ids = [document.kb_doc_id for document in documents]
    if current_ids != frozen_ids:
        code = "KB_MEMBER_MISSING" if sorted(current_ids) != sorted(frozen_ids) else "KB_INTEGRITY_MISMATCH"
        raise _integrity(code, "knowledge base index version member set does not match the frozen snapshot")
    try:
        chunking = ChunkingConfig.model_validate(row.chunking)
        expected = build_version_index(row.kb_id, documents, chunking, row.embedding["source"], row.embedding.get("models"))
    except KbError as exc:
        raise _integrity("KB_INTEGRITY_MISMATCH", f"{exc.code}: knowledge base index integrity mismatch") from exc
    if canonical(expected.documents) != canonical(row.documents) or canonical(expected.chunks) != canonical(row.chunks):
        raise _integrity("KB_CONTENT_DRIFT", "knowledge base index member content drifted from the frozen snapshot")
    if (
        expected.index_digest != row.index_digest
        or expected.chunking_version != row.chunking_version
        or canonical(expected.embedding) != canonical(row.embedding)
        or canonical(expected.vector_index) != canonical(row.vector_index)
        or canonical(expected.neural_index) != canonical(row.neural_index)
    ):
        raise _integrity("KB_INTEGRITY_MISMATCH", "knowledge base index integrity mismatch")


# ---- recall: real scoring with stage reuse from runtime.rag.ranking / vectors ----


class _ScoredChunk:
    """Duck-typed adapter so ranking.bm25/rerank (reading .chunk_id/.ordinal/.text) work unchanged."""

    def __init__(self, chunk: dict[str, Any]) -> None:
        self.chunk_id = f"{chunk['kb_doc_id']}:{chunk['ordinal']}"
        self.kb_doc_id = chunk["kb_doc_id"]
        self.filename = chunk["filename"]
        self.ordinal = chunk["ordinal"]
        self.start = chunk["start"]
        self.end = chunk["end"]
        self.text = chunk["text"]
        self.sha256 = chunk["sha256"]


class RecallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int | None = Field(default=None, ge=1)
    query: str = Field(min_length=1, max_length=2000)
    mode: Literal["keyword", "vector", "hybrid", "rerank"] = "keyword"
    k: int = Field(default=DEFAULT_TOP_K, ge=1, le=RECALL_K_MAX)
    threshold: float = Field(default=0.0, ge=0.0, le=1.0)
    rrf_k: int = Field(default=60, ge=1, le=1000)


class RecallParams(BaseModel):
    """A/B 对比中的一侧参数（不含 query：同一次比对共用一个 query）。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    version: int | None = Field(default=None, ge=1)
    mode: Literal["keyword", "vector", "hybrid", "rerank"] = "keyword"
    k: int = Field(default=DEFAULT_TOP_K, ge=1, le=RECALL_K_MAX)
    threshold: float = Field(default=0.0, ge=0.0, le=1.0)
    rrf_k: int = Field(default=60, ge=1, le=1000)


class CompareRequest(BaseModel):
    """A/B 对比请求：同一 query、两套参数（可跨索引版本）。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(min_length=1, max_length=2000)
    left: RecallParams = Field(default_factory=RecallParams)
    right: RecallParams = Field(default_factory=RecallParams)


def recall_request_of(query: str, params: RecallParams) -> RecallRequest:
    """把一侧参数展开成完整的 RecallRequest（query 共享，version 由调用方单独处理）。"""
    return RecallRequest(
        query=query, mode=params.mode, k=params.k, threshold=params.threshold, rrf_k=params.rrf_k
    )


def recall_diff(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """两次真实召回结果的差异（overlap / only_left / only_right）。

    只做集合与位次比较，不重新计算分数：分数一律以各自 payload 为准（服务端真实打分）。
    """
    def index(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {hit["chunk_id"]: hit for hit in payload.get("results") or []}

    lmap, rmap = index(left), index(right)
    common = [cid for cid in lmap if cid in rmap]
    common.sort(key=lambda cid: lmap[cid]["rank"])
    overlap = [
        {
            "chunk_id": cid,
            "filename": lmap[cid]["filename"],
            "ordinal": lmap[cid]["ordinal"],
            "left_rank": lmap[cid]["rank"],
            "right_rank": rmap[cid]["rank"],
            "left_score": lmap[cid]["score"],
            "right_score": rmap[cid]["score"],
            "rank_delta": lmap[cid]["rank"] - rmap[cid]["rank"],
        }
        for cid in common
    ]
    only_left = [
        {"chunk_id": cid, "filename": h["filename"], "ordinal": h["ordinal"], "rank": h["rank"], "score": h["score"]}
        for cid, h in sorted(lmap.items(), key=lambda item: item[1]["rank"])
        if cid not in rmap
    ]
    only_right = [
        {"chunk_id": cid, "filename": h["filename"], "ordinal": h["ordinal"], "rank": h["rank"], "score": h["score"]}
        for cid, h in sorted(rmap.items(), key=lambda item: item[1]["rank"])
        if cid not in lmap
    ]
    return {
        "overlap": overlap,
        "only_left": only_left,
        "only_right": only_right,
        "counts": {
            "left": len(lmap),
            "right": len(rmap),
            "overlap": len(overlap),
            "only_left": len(only_left),
            "only_right": len(only_right),
        },
    }


def rrf_fuse(lexical: list[dict[str, Any]], vector: list[dict[str, Any]], rrf_k: int) -> list[dict[str, Any]]:
    """Parameterized RRF with the exact ``ranking.fuse`` formula; rrf_k=60 reproduces it byte-for-byte."""
    from runtime.rag.ranking import ordered

    scores: dict[str, dict[str, Any]] = {}
    for stage in (lexical, vector):
        for item in stage:
            entry = scores.setdefault(item["chunk_id"], {"chunk_id": item["chunk_id"], "ordinal": item["ordinal"], "score": 0.0})
            entry["score"] += 1 / (rrf_k + item["rank"])
    return ordered(list(scores.values()))


def highlight_spans(text: str, query: str) -> list[dict[str, Any]]:
    """Server-side term spans (R-KB-04): every span's text exists verbatim in the chunk."""
    from runtime.rag.retrieval import terms

    spans: list[dict[str, Any]] = []
    for term in sorted(terms(query)):
        lowered = text.lower()
        needle = term.lower()
        start = lowered.find(needle)
        while start != -1 and len(spans) < 32:
            end = start + len(term)
            spans.append({"start": start, "end": end, "term": text[start:end]})
            start = lowered.find(needle, end)
    return spans


def recall(row: RagKbIndexVersion, request: RecallRequest) -> dict[str, Any]:
    """Full recomputation over the frozen version payload; no stored scores are trusted."""
    from runtime.rag import ranking, retrieval, vectors

    query = request.query
    if not query.strip():
        raise KbError("KB_QUERY_INVALID", "recall requires a nonempty query")
    chunks = [_ScoredChunk(chunk) for chunk in row.chunks]
    by_id = {chunk.chunk_id: chunk for chunk in chunks}
    mode = request.mode

    keyword_stage: list[dict[str, Any]] = []
    vector_stage: list[dict[str, Any]] = []
    lexical: list[dict[str, Any]] = []
    fusion: list[dict[str, Any]] = []
    reranked: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]]

    if mode == "keyword":
        query_terms = retrieval.terms(query)
        scored = sorted(
            ((len(query_terms & retrieval.terms(chunk.text)), chunk) for chunk in chunks),
            key=lambda item: (-item[0], item[1].filename, item[1].ordinal),
        )
        keyword_stage = [
            {"chunk_id": chunk.chunk_id, "ordinal": chunk.ordinal, "score": float(score), "rank": rank}
            for rank, (score, chunk) in enumerate((item for item in scored if item[0] > 0), 1)
        ]
        candidates = keyword_stage
        algorithm = {"keyword": ALGORITHM_KEYWORD}
    else:
        if row.vector_index is None and row.neural_index is None:
            raise KbError("KB_INDEX_UNAVAILABLE", "the requested version has no embedding index")
        if row.vector_index is not None:
            raw = vectors.rank(row.vector_index, query)
            query_features = set(vectors.features(query))
            vector_stage = ranking.ordered(
                [
                    item
                    for item in raw
                    if item["score"] >= ranking.VECTOR_MIN_SIMILARITY
                    and query_features.intersection(vectors.features(by_id[item["chunk_id"]].text))
                ]
            )
        else:
            vector_stage = _neural_vector_stage(row, query)
        if mode == "vector":
            candidates = vector_stage
            algorithm = {"vector": "signed-feature-hash-cosine-v1" if row.vector_index is not None else "pretrained-onnx-cosine-v1"}
        else:
            lexical = ranking.bm25(chunks, query)
            fusion = rrf_fuse(lexical, vector_stage, request.rrf_k)
            if mode == "hybrid":
                candidates = fusion
                algorithm = {"fusion": "bm25-cosine-rrf-v1", "rrf_k": request.rrf_k}
            else:  # rerank: fusion candidates + real reranking stage
                if row.neural_index is not None:
                    reranked = _neural_rerank(row, fusion, by_id, query)
                    algorithm = {"rerank": ALGORITHM_NEURAL}
                else:
                    reranked = ranking.rerank(fusion, chunks, query)
                    algorithm = {"rerank": ranking.RERANKER}
                candidates = reranked

    def stage_score(stage: list[dict[str, Any]], chunk_id: str) -> float | None:
        return next((item["score"] for item in stage if item["chunk_id"] == chunk_id), None)

    results = []
    for item in candidates[: request.k]:
        if item["score"] < request.threshold:
            continue
        chunk = by_id[item["chunk_id"]]
        results.append(
            {
                "kb_doc_id": chunk.kb_doc_id,
                "filename": chunk.filename,
                "ordinal": chunk.ordinal,
                "chunk_id": chunk.chunk_id,
                "chunk_sha256": chunk.sha256,
                "start": chunk.start,
                "end": chunk.end,
                "text": chunk.text,
                "score": item["score"],
                "rank": item["rank"],
                "spans": highlight_spans(chunk.text, query),
                "stage_scores": {
                    "keyword": stage_score(keyword_stage, chunk.chunk_id),
                    "bm25": stage_score(lexical, chunk.chunk_id),
                    "vector": stage_score(vector_stage, chunk.chunk_id),
                    "fusion": stage_score(fusion, chunk.chunk_id),
                    "rerank": stage_score(reranked, chunk.chunk_id),
                },
            }
        )
    return {
        "schema": SEARCH_SCHEMA,
        "kb_id": row.kb_id,
        "version": row.version,
        "index_digest": row.index_digest,
        "query_sha256": _sha(query),
        "mode": mode,
        "params": {"k": request.k, "threshold": request.threshold, "rrf_k": request.rrf_k},
        "matched": bool(results),
        "results": results,
        "stages": {"keyword": keyword_stage, "bm25": lexical, "vector": vector_stage, "fusion": fusion, "rerank": reranked},
        "algorithm": algorithm,
    }


def _neural_vector_stage(row: RagKbIndexVersion, query: str) -> list[dict[str, Any]]:
    from runtime.rag import neural_models
    from runtime.rag.neural_index import MIN_SIMILARITY, _ordered

    try:
        query_vector = neural_models.embed_texts([query])[0]
    except neural_models.NeuralModelError as exc:
        raise KbError(exc.code, "local neural embedding inference failed") from exc
    norm = math.sqrt(sum(value * value for value in query_vector))
    scored: list[dict[str, Any]] = []
    for chunk_row in row.neural_index["chunks"]:
        vector = chunk_row["vector"]
        vnorm = math.sqrt(sum(value * value for value in vector))
        score = sum(a * b for a, b in zip(query_vector, vector, strict=True)) / (norm * vnorm) if norm and vnorm else 0.0
        if score >= MIN_SIMILARITY:
            scored.append({"chunk_id": chunk_row["chunk_id"], "ordinal": chunk_row["ordinal"], "score": score})
    return _ordered(scored)


def _neural_rerank(row: RagKbIndexVersion, candidates: list[dict[str, Any]], by_id: dict[str, Any], query: str) -> list[dict[str, Any]]:
    from runtime.rag import neural_models
    from runtime.rag.neural_index import _ordered

    if not candidates:
        return []
    try:
        logits = neural_models.rerank_pairs(query, [by_id[item["chunk_id"]].text for item in candidates])
    except neural_models.NeuralModelError as exc:
        raise KbError(exc.code, "local neural reranker inference failed") from exc
    if len(logits) != len(candidates):
        raise KbError("RAG_NEURAL_INFERENCE_FAILED", "neural reranker result count mismatch")
    return _ordered([{**item, "score": score} for item, score in zip(candidates, logits, strict=True)])


# ---- D8 mount contract + preflight (single validate source for match display AND save, Q5) ----


def context_cost_estimate(row: RagKbIndexVersion, top_k: int = DEFAULT_TOP_K) -> int:
    """Declared approximation: chars/3 (context.budget.estimate_tokens) over the k largest chunks (worst case)."""
    largest = sorted((len(chunk["text"]) for chunk in row.chunks), reverse=True)[:top_k]
    return sum(estimate_tokens("x" * length) for length in largest)


def mount_contract(row: RagKbIndexVersion) -> dict[str, Any]:
    return {
        "protocol": CONTRACT_PROTOCOL,
        "type": "RAG",
        "kb_id": row.kb_id,
        "version": row.version,
        "version_fingerprint": row.index_digest,
        "consumption": {
            "config_key": "synthetic_rag_kb",
            "reference": {"kb_id": row.kb_id, "version": row.version, "index_digest": row.index_digest, "top_k": DEFAULT_TOP_K},
        },
        "context_cost_estimate_tokens": context_cost_estimate(row),
        "cost_basis": "estimated:chars-div-3,k-largest-chunks-worst-case",
        "risk_level": "read",
        "requires": {"agent_data_class": "public", "agent_profile": "model-free-rag"},
        "dependencies": {"embedding": row.embedding},
        "status": row.status,
    }


class KbReference(BaseModel):
    """Frozen mount reference: kb_id@version + index fingerprint (drift is detectable)."""

    model_config = ConfigDict(extra="forbid", strict=True)
    kb_id: str
    version: int = Field(ge=1)
    index_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    top_k: int = Field(default=DEFAULT_TOP_K, ge=1, le=RECALL_K_MAX)

    def config(self) -> dict[str, Any]:
        return {"synthetic_rag_kb": self.model_dump()}


def reference_of(config: dict[str, Any] | None) -> KbReference | None:
    if not config or "synthetic_rag_kb" not in config:
        return None
    try:
        return KbReference.model_validate(config["synthetic_rag_kb"])
    except ValueError as exc:  # shape errors are stable rejections, never silent fallbacks
        raise KbError("KB_REFERENCE_INVALID", "knowledge base mount reference is invalid") from exc


def retrieval_limit(config: dict[str, Any] | None) -> int:
    """Agent retrieval partition budget: context_metering override or BLOCK_ORDER default (Q6)."""
    raw = ((config or {}).get("context_metering") or {}).get("limits") or {}
    value = raw.get(RETRIEVAL_PARTITION)
    return value if isinstance(value, int) and value > 0 else RETRIEVAL_DEFAULT_BUDGET


DEFAULT_TOOLS = ["echo"]


class AgentSnapshotPayload(BaseModel):
    """待保存的 agent 版本快照的请求形状（R-4/R-5 单一契约，两个入口共用）。

    - ``config``：该版本的完整 config（data_class / tools / context_metering）；风险与预算只从这里取；
    - ``agent_id``/``version``：可选的版本绑定；一旦声明就必须解析到该版本（伪造/不可解析绑定拒绝），
      已固定的非草稿版本不允许被失真快照覆盖。
    """

    model_config = ConfigDict(extra="forbid")
    agent_id: str | None = Field(default=None, min_length=1, max_length=64)
    version: str | None = Field(default=None, min_length=1, max_length=32)
    config: dict[str, Any] = Field(default_factory=dict)


def risk_signature(config: dict[str, Any] | None) -> tuple[Any, str]:
    """The two existing risk rules as a comparable signature (QR01: one rule set, two gates).

    ``data_class`` defaults to public and ``tools`` to the ``["echo"]`` baseline exactly as
    the accept/reject rules below do; the signature exists so a pending save snapshot and a
    stored immutable version can be compared without inventing a second policy.
    """
    value = config or {}
    return (value.get("data_class", "public"), canonical(value.get("tools", DEFAULT_TOOLS)))


def retrieval_limit_of(agent: Any) -> int:
    """Retrieval budget from the authoritative agent snapshot ONLY (QR01-B4 / N8 / R-7).

    The same source as the risk rules: a request body can never raise (nor lower) the ceiling
    by self-reporting ``context_metering`` — only the agent version snapshot decides. When the
    snapshot carries no explicit limit the frozen default applies.
    """
    agent_config = getattr(agent, "config", None)
    return retrieval_limit(agent_config if isinstance(agent_config, dict) else None)


@dataclass(frozen=True)
class AgentSnapshot:
    """Authoritative agent-version snapshot for a KB gate decision (QR01).

    ``source`` distinguishes the provenance so callers (and ``validate_reference``) can tell a
    binding-confirmed snapshot from a bare pending shell:

    - ``stored``: read from the persisted ``t_agent_version`` row (Builder /match);
    - ``pending-bound``: the version being saved, with a ``(agent_id, version)`` binding that
      resolved in the store;
    - ``pending``: the version being saved, without a binding (a brand-new draft that the
      runtime store cannot know yet).

    Risk fields are read from ``config`` — never invented from defaults — and only the
    ``stored``/``pending-bound`` sources are backed by a persisted version.
    """

    agent_id: str | None
    version: str | None
    config: dict[str, Any]
    source: Literal["pending", "pending-bound", "stored"]


async def _stored_agent(session: AsyncSession, principal: Principal, agent_id: str, version: str) -> Any:
    return await session.scalar(
        select(db.AgentVersion).where(
            db.AgentVersion.tenant_id == principal.tenant_id,
            db.AgentVersion.agent_id == agent_id,
            db.AgentVersion.version == version,
        )
    )


async def agent_snapshot(
    session: AsyncSession,
    principal: Principal,
    agent_id: str | None,
    version: str | None,
    *,
    pending_config: dict[str, Any] | None = None,
) -> AgentSnapshot | None:
    """Single snapshot authority shared by save preflight, /match and the legacy entry (QR01).

    ``pending_config`` is the agent-version snapshot being saved. Rules (B3 criteria QR01-N6):

    - a declared ``(agent_id, version)`` binding MUST resolve; otherwise the request is a
      forged/unknown binding and is rejected instead of falling back to a permissive check;
    - an already immutable (non-draft) stored version must not be shadowed by a diverging
      pending snapshot → ``KB_AGENT_SNAPSHOT_MISMATCH``;
    - a draft row may legitimately be replaced by the pending snapshot (that is the save);
    - returns ``None`` only when nothing at all was supplied (no pending config, no stored
      row), so callers decide fail-closed explicitly.
    """
    declared = bool(agent_id) or bool(version)
    if declared and not (agent_id and version):
        raise KbError("KB_AGENT_SNAPSHOT_INVALID", "agent snapshot binding requires both agent_id and version")
    if pending_config is not None:
        if not isinstance(pending_config, dict):
            raise KbError("KB_AGENT_SNAPSHOT_INVALID", "pending agent version snapshot must be an object")
        if declared:
            stored = await _stored_agent(session, principal, str(agent_id), str(version))
            if stored is None:
                raise KbError("KB_AGENT_SNAPSHOT_INVALID", "declared agent version binding does not resolve")
            if stored.status != "draft" and risk_signature(stored.config) != risk_signature(pending_config):
                raise KbError(
                    "KB_AGENT_SNAPSHOT_MISMATCH",
                    "pending agent version snapshot contradicts the immutable stored version",
                )
            return AgentSnapshot(agent_id, version, pending_config, "pending-bound")
        return AgentSnapshot(agent_id, version, pending_config, "pending")
    if not declared:
        return None
    stored = await _stored_agent(session, principal, str(agent_id), str(version))
    if stored is None:
        return None
    return AgentSnapshot(str(agent_id), str(version), stored.config or {}, "stored")


async def require_agent_snapshot(
    session: AsyncSession,
    principal: Principal,
    agent_id: str | None = None,
    version: str | None = None,
    *,
    pending_config: dict[str, Any] | None = None,
) -> AgentSnapshot:
    """Fail-closed snapshot resolution for every KB preflight entry point (R-4 / R-5).

    A missing snapshot is ``422 KB_AGENT_SNAPSHOT_REQUIRED`` (request contract violation), never
    "judge whatever the request body claims". Snapshot shape/forgery codes keep their own
    stable identifiers. Used by ``/v1/rag/kb/validate`` and the legacy ``/v1/rag/validate``
    KB dispatch so the two gates share one resolver.
    """
    if pending_config is None:
        raise HTTPException(
            422,
            "knowledge base mount validation requires the agent version snapshot being saved",
            headers={"X-KB-Code": "KB_AGENT_SNAPSHOT_REQUIRED"},
        )
    try:
        snapshot = await agent_snapshot(session, principal, agent_id, version, pending_config=pending_config)
    except KbError as exc:
        status = 422 if exc.code == "KB_AGENT_SNAPSHOT_INVALID" else 409
        raise HTTPException(status, str(exc), headers={"X-KB-Code": exc.code}) from exc
    if snapshot is None:  # unreachable with a pending config; kept as an explicit fail-closed guard
        raise HTTPException(
            422,
            "knowledge base mount validation requires the agent version snapshot being saved",
            headers={"X-KB-Code": "KB_AGENT_SNAPSHOT_REQUIRED"},
        )
    return snapshot


async def validate_reference(
    session: AsyncSession,
    principal: Principal,
    config: dict[str, Any] | None,
    *,
    agent: Any | None = None,
    on_deny: Any | None = None,
) -> dict[str, Any]:
    """One validate path for Builder match display AND save preflight (Q5 same source).

    Order: reference shape -> authoritative agent snapshot -> KB visible/active/authorized
    -> version exists and is complete -> fingerprint drift -> agent contract requirements
    -> retrieval budget -> frozen member set/integrity.
    Rejections raise HTTPException with a stable KB_* code (R-KB-10/12) and call
    ``on_deny(code, detail)`` when provided so callers persist the denial trail.

    QR01 (R-4/R-7): risk constraints are never skipped and are read ONLY from the agent
    version snapshot. ``agent`` is mandatory: a missing snapshot is ``KB_AGENT_SNAPSHOT_REQUIRED``
    (never "judge the request body's own claims"), a structurally hollow pending snapshot is
    the same rejection, and a forged/unresolvable binding is ``KB_AGENT_SNAPSHOT_INVALID``.
    The retrieval budget uses the same snapshot as its single source.
    QR03: completeness is checked against the version's own frozen members, so unrelated
    library documents never invalidate an already-fixed version.
    """

    def reject(code: str, detail: str, status: int = 409, extra: dict[str, Any] | None = None) -> NoReturn:
        if on_deny is not None:
            on_deny(code, {"config_key": "synthetic_rag_kb", **(extra or {})})
        raise HTTPException(status, detail, headers={"X-KB-Code": code})

    try:
        reference = reference_of(config)
    except KbError as exc:  # shape errors are stable 422s, not a 500 through the API layer
        reject(exc.code, str(exc), 422)
    if reference is None:
        reject("KB_REFERENCE_INVALID", "knowledge base mount reference required", 422)
    if agent is None:
        reject(
            "KB_AGENT_SNAPSHOT_REQUIRED",
            "knowledge base mount validation requires the agent version snapshot being saved",
            422,
            extra={"agent_snapshot": "missing"},
        )
    agent_config = getattr(agent, "config", None)
    if not isinstance(agent_config, dict):
        reject("KB_AGENT_SNAPSHOT_INVALID", "agent version snapshot shape is invalid", 422, extra={"agent_snapshot": "invalid"})
    if getattr(agent, "source", None) == "pending" and not agent_config:
        # Hollow shell: nothing about the version being saved, and no binding to resolve it.
        # Treat exactly like a missing snapshot (R-7) instead of defaulting to public/echo.
        reject(
            "KB_AGENT_SNAPSHOT_REQUIRED",
            "knowledge base mount validation requires a nonempty agent version snapshot",
            422,
            extra={"agent_snapshot": "empty"},
        )
    kb = await session.get(RagKb, reference.kb_id, populate_existing=True)
    if kb is None or kb.tenant_id != principal.tenant_id:
        reject("KB_UNAUTHORIZED", "knowledge base unavailable", 404)
    if not kb_allowed(kb, principal):
        reject("KB_UNAUTHORIZED", "knowledge base not authorized for the current identity", 403)
    row = await session.get(RagKbIndexVersion, (reference.kb_id, reference.version), populate_existing=True)
    if row is None:
        reject("KB_INDEX_NOT_READY", "knowledge base index version not built", 404)
    if not row.chunks or not row.index_digest or (row.vector_index is None and row.neural_index is None):
        reject("KB_INDEX_NOT_READY", "knowledge base index version incomplete", 409)
    if row.index_digest != reference.index_digest:
        reject("KB_FINGERPRINT_DRIFT", "knowledge base index fingerprint drifted; re-pin the current version")
    if row.status != "active":
        # Rollback/version evolution retired this version: saved references fail closed
        # (SCHEMA_STALE-family semantics, R-KB-06/10), never silently resolve elsewhere.
        reject("KB_VERSION_RETIRED", "the referenced knowledge base index version is retired; re-pin an active version")
    if agent_config.get("data_class", "public") != "public":
        reject("KB_RISK_EXCEEDED", "knowledge base mounts require public-data agents")
    if agent_config.get("tools", DEFAULT_TOOLS) not in ([], DEFAULT_TOOLS):
        reject("KB_RISK_EXCEEDED", "knowledge base mounts require model-free agents without extra tools")
    limit = retrieval_limit_of(agent)
    cost = context_cost_estimate(row, reference.top_k)
    if cost > limit:
        reject(
            "KB_BUDGET_EXCEEDED",
            f"knowledge base mount cost {cost} exceeds retrieval partition budget {limit}; rejected without truncation",
            409,
            extra={"cost_tokens": cost, "retrieval_budget": limit},
        )
    try:
        documents = await version_members(session, row)
        verify_version(row, documents)
    except HTTPException as exc:
        # Route integrity rejections through on_deny so the denial trail keeps a stable code.
        reject((exc.headers or {}).get("X-KB-Code", "KB_INTEGRITY_MISMATCH"), str(exc.detail), exc.status_code)
    return {"protocol": "synthetic-kb-mount-v1", "reference": reference.model_dump(), "contract": mount_contract(row)}


DENIAL_ACTION = "rag.kb.validate_denied"
DENIAL_PROTOCOL = "kb-validate-denied-v1"


def denial_audit(
    principal: Principal,
    code: str,
    config: dict[str, Any] | None = None,
    *,
    agent_id: str | None = None,
    agent_version: str | None = None,
) -> db.Audit:
    """One readable denial row per rejected KB preflight (C-SEL-12 / QR01-N7).

    Shared by ``/v1/rag/kb/validate`` and the legacy ``/v1/rag/validate`` KB dispatch so both
    entry points leave the same audit shape (stable code + binding digest + zero side effects).
    """
    detail: dict[str, Any] = {"config_key": "synthetic_rag_kb", "reason_code": code}
    try:
        reference = reference_of(config)
    except KbError:
        reference = None
    if reference is not None:
        detail.update(kb_id=reference.kb_id, version=reference.version, index_digest=reference.index_digest)
    if agent_id is not None or agent_version is not None:
        detail.update(agent_id=agent_id, agent_version=agent_version, agent_snapshot="pending")
        if agent_id and agent_version:
            detail.update(agent_binding="declared")
    payload = {
        "protocol": DENIAL_PROTOCOL,
        "reason_code": code,
        "purpose": "kb_mount_validate",
        "tenant_id": principal.tenant_id,
        "subject": principal.subject,
        "zero_side_effects": True,
        **detail,
    }
    return db.Audit(
        actor=principal.subject,
        act=principal.actor,
        tenant_id=principal.tenant_id,
        auth_method=principal.auth_method,
        action=DENIAL_ACTION,
        object="ragkb:" + str(detail.get("kb_id") or "unknown"),
        result="denied",
        detail=payload,
    )


MATCH_HINTS = {
    "KB_UNAUTHORIZED": "去授权：知识库未授权当前身份",
    "KB_INDEX_NOT_READY": "去建索引：所选知识库尚无完整索引版本",
    "KB_RISK_EXCEEDED": "调整Agent配置：知识库挂载要求公共数据且无额外工具",
    "KB_BUDGET_EXCEEDED": "调整预算：知识库挂载预估超出retrieval分区预算",
    "KB_FINGERPRINT_DRIFT": "重新固定版本：索引指纹已漂移",
    "KB_VERSION_RETIRED": "重新固定版本：所引索引版本已被回滚/演进退役",
    "KB_REFERENCE_INVALID": "修正挂载引用：引用形状不完整",
    "KB_AGENT_SNAPSHOT_REQUIRED": "补齐Agent版本快照：保存预检必须带待保存版本的 config（缺失/空壳不接受）",
    "KB_AGENT_SNAPSHOT_INVALID": "修正Agent版本快照：快照 config 形状非法或声明的版本绑定解析不到",
    "KB_AGENT_SNAPSHOT_MISMATCH": "核对Agent版本：快照与已固定版本的风险配置不一致",
    "KB_MEMBER_MISSING": "修复知识库成员：索引版本引用的文档已被删除",
    "KB_CONTENT_DRIFT": "重新建索引：成员内容或摘要与冻结版本不一致",
    "KB_INTEGRITY_MISMATCH": "重新建索引：索引载荷与冻结版本不一致",
}
