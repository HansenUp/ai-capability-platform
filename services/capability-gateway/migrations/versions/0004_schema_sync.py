"""cg_schema_sync：手动 Schema 同步快照与评审状态（F3，不可变版本行）。

内容列（tools / tools_digest / diff / base_manifest_hash）写入后不再更新；评审只改
status / reviewed_at / reviewed_by / review_note。纯增量：不改写、不删除既有表与行。

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-13 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cg_schema_sync",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("connector", sa.String(128), nullable=False),
        sa.Column("connector_version", sa.String(32), nullable=False),
        sa.Column("base_manifest_hash", sa.String(64), nullable=True),
        sa.Column("tools", sa.JSON(), nullable=False),
        sa.Column("tools_digest", sa.String(64), nullable=False),
        sa.Column("diff", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("reviewed_at", sa.Float(), nullable=True),
        sa.Column("reviewed_by", sa.String(256), nullable=True),
        sa.Column("review_note", sa.String(512), nullable=True),
    )
    op.create_index("ix_cg_schema_sync_connector", "cg_schema_sync", ["connector", "created_at"])
    op.create_index("ix_cg_schema_sync_status", "cg_schema_sync", ["status"])


def downgrade() -> None:
    op.drop_index("ix_cg_schema_sync_status", table_name="cg_schema_sync")
    op.drop_index("ix_cg_schema_sync_connector", table_name="cg_schema_sync")
    op.drop_table("cg_schema_sync")
