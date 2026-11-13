"""Immutable local synthetic document and chunk index records."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from runtime.state import db


class RagDocument(db.Base):
    __tablename__ = "t_rag_document"
    document_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    owner: Mapped[str] = mapped_column(String(128))
    version: Mapped[str] = mapped_column(String(32), default="1")
    filename: Mapped[str] = mapped_column(String(128))
    content: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    index_digest: Mapped[str] = mapped_column(String(64))
    vector_index: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    vector_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    neural_index: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    neural_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str] = mapped_column(String(64), default="synthetic-txt-char512-overlap64-v1")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    subjects: Mapped[list[str]] = mapped_column(JSON, default=list)
    groups: Mapped[list[str]] = mapped_column(JSON, default=list)
    roles: Mapped[list[str]] = mapped_column(JSON, default=list)
    request_id: Mapped[str] = mapped_column(String(36))
    request_digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(db.UTCDateTime, default=lambda: datetime.now(UTC))
    __table_args__ = (UniqueConstraint("tenant_id", "owner", "request_id", name="uq_rag_upload_request"),)


class RagChunk(db.Base):
    __tablename__ = "t_rag_chunk"
    chunk_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("t_rag_document.document_id"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    __table_args__ = (UniqueConstraint("document_id", "ordinal", name="uq_rag_chunk_ordinal"),)
