"""R-KB 重索引任务队列（F4 切片2）：轻量异步重索引任务行。

纯增量（模式对齐 0024）：只新建 ``t_rag_kb_reindex_job``，不改写 ``t_rag_kb`` / ``t_rag_kb_index_version``
等既有表与行；同步建版本端点（POST /kbs/{kb_id}/index-versions）语义不变。

``open_key`` 为内部并发闸门：任务处于 queued/running 时等于 ``kb_id``，终结（succeeded/failed）时置 NULL，
配合唯一索引在数据库层保证"同一 KB 同时只有一条未终结任务"（SQLite/MySQL 的唯一索引都允许多个 NULL，
因此无需依赖各数据库不同的部分索引语法）。
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_rag_kb_reindex_job",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kb_id", sa.String(36), sa.ForeignKey("t_rag_kb.kb_id"), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("requested_by", sa.String(128), nullable=False),
        # queued|running|succeeded|failed
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("from_version", sa.Integer(), nullable=True),
        sa.Column("to_version", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(512), nullable=True),
        sa.Column("chunking_json", sa.JSON(), nullable=False),
        sa.Column("embedding_model", sa.String(64), nullable=False),
        sa.Column("neural_models", sa.JSON(), nullable=True),
        sa.Column("document_ids", sa.JSON(), nullable=True),
        sa.Column("expected_kb_revision", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("open_key", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "requested_by", "request_id", name="uq_rag_kb_reindex_request"),
        sa.UniqueConstraint("open_key", name="uq_rag_kb_reindex_open"),
    )
    op.create_index("ix_t_rag_kb_reindex_job_kb", "t_rag_kb_reindex_job", ["kb_id", "created_at"])
    op.create_index("ix_t_rag_kb_reindex_job_status", "t_rag_kb_reindex_job", ["status"])


def downgrade() -> None:
    op.drop_index("ix_t_rag_kb_reindex_job_status", table_name="t_rag_kb_reindex_job")
    op.drop_index("ix_t_rag_kb_reindex_job_kb", table_name="t_rag_kb_reindex_job")
    op.drop_table("t_rag_kb_reindex_job")
