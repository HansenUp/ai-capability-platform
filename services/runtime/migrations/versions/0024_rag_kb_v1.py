"""R-KB knowledge-base first-class objects: KB, member documents, immutable index versions, eval sets.

Cold additive migration (Q1 ruling): the legacy single-document domain
(``t_rag_document`` / ``t_rag_chunk``) is NOT touched, wrapped or rewritten;
RAG08 evidence stays byte-reproducible (R-KB-11).
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_rag_kb",
        sa.Column("kb_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner", sa.String(128), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("chunking", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("active_version", sa.Integer(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("subjects", sa.JSON(), nullable=False),
        sa.Column("groups", sa.JSON(), nullable=False),
        sa.Column("roles", sa.JSON(), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "owner", "request_id", name="uq_rag_kb_request"),
    )
    op.create_index("ix_t_rag_kb_tenant", "t_rag_kb", ["tenant_id"])
    op.create_table(
        "t_rag_kb_document",
        sa.Column("kb_doc_id", sa.String(36), primary_key=True),
        sa.Column("kb_id", sa.String(36), sa.ForeignKey("t_rag_kb.kb_id"), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner", sa.String(128), nullable=False),
        sa.Column("filename", sa.String(128), nullable=False),
        sa.Column("format", sa.String(8), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("parse_status", sa.String(16), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("kb_id", "filename", name="uq_rag_kb_document_filename"),
        sa.UniqueConstraint("kb_id", "request_id", name="uq_rag_kb_document_request"),
    )
    op.create_index("ix_t_rag_kb_document_kb", "t_rag_kb_document", ["kb_id"])
    op.create_table(
        "t_rag_kb_index_version",
        sa.Column("kb_id", sa.String(36), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner", sa.String(128), nullable=False),
        # active|retired; ONLY rollback transitions mutate this column (RB01 semantics).
        # payload columns (chunking/embedding/documents/chunks/index/vector) are immutable.
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("chunking", sa.JSON(), nullable=False),
        sa.Column("chunking_version", sa.String(64), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=False),
        sa.Column("documents", sa.JSON(), nullable=False),
        sa.Column("chunks", sa.JSON(), nullable=False),
        sa.Column("index_digest", sa.String(64), nullable=False),
        sa.Column("vector_index", sa.JSON(), nullable=True),
        sa.Column("neural_index", sa.JSON(), nullable=True),
        sa.Column("reason", sa.String(256), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "t_rag_kb_evalset",
        sa.Column("evalset_id", sa.String(36), primary_key=True),
        sa.Column("kb_id", sa.String(36), sa.ForeignKey("t_rag_kb.kb_id"), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner", sa.String(128), nullable=False),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("kb_version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("cases", sa.JSON(), nullable=False),
        sa.Column("frozen_cases", sa.JSON(), nullable=True),
        sa.Column("evalset_digest", sa.String(64), nullable=True),
        sa.Column("dataset_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_t_rag_kb_evalset_kb", "t_rag_kb_evalset", ["kb_id"])
    op.create_table(
        "t_rag_kb_evalset_operation",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner", sa.String(128), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.UniqueConstraint("tenant_id", "owner", "action", "request_id", name="uq_rag_kb_evalset_request"),
    )


def downgrade() -> None:
    op.drop_table("t_rag_kb_evalset_operation")
    op.drop_table("t_rag_kb_evalset")
    op.drop_table("t_rag_kb_index_version")
    op.drop_index("ix_t_rag_kb_document_kb", table_name="t_rag_kb_document")
    op.drop_table("t_rag_kb_document")
    op.drop_index("ix_t_rag_kb_tenant", table_name="t_rag_kb")
    op.drop_table("t_rag_kb")
