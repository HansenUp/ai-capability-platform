"""Immutable bounded synthetic text document/chunk indexes."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_rag_document",
        sa.Column("document_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner", sa.String(128), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("filename", sa.String(128), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("index_digest", sa.String(64), nullable=False),
        sa.Column("parser_version", sa.String(64), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("subjects", sa.JSON(), nullable=False),
        sa.Column("groups", sa.JSON(), nullable=False),
        sa.Column("roles", sa.JSON(), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "owner", "request_id", name="uq_rag_upload_request"),
    )
    op.create_table(
        "t_rag_chunk",
        sa.Column("chunk_id", sa.String(80), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("t_rag_document.document_id"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.UniqueConstraint("document_id", "ordinal", name="uq_rag_chunk_ordinal"),
    )
    op.create_index("ix_t_rag_chunk_document_id", "t_rag_chunk", ["document_id"])


def downgrade() -> None:
    op.drop_index("ix_t_rag_chunk_document_id", table_name="t_rag_chunk")
    op.drop_table("t_rag_chunk")
    op.drop_table("t_rag_document")
