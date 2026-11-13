"""cg_invoke_test：调用测试台试跑审计（F3，append-only；不是 Run）。

纯增量：不改写、不删除既有表与行。测试台不创建 Run / RunEvent / ToolOperation（那些表在 Runtime 侧，本表独立）。

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-13 10:30:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cg_invoke_test",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("capability_id", sa.String(128), nullable=False),
        sa.Column("tool", sa.String(128), nullable=False),
        sa.Column("tenant", sa.String(64), nullable=False, server_default="default"),
        sa.Column("actor", sa.String(256), nullable=False, server_default=""),
        sa.Column("operator", sa.String(256), nullable=False, server_default=""),
        sa.Column("risk_level", sa.String(16), nullable=False, server_default="read"),
        sa.Column("dry_run_declared", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status_code", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("duration_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("output_digest", sa.String(64), nullable=True),
        sa.Column("output_preview", sa.JSON(), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_cg_invoke_test_cap", "cg_invoke_test", ["capability_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_cg_invoke_test_cap", table_name="cg_invoke_test")
    op.drop_table("cg_invoke_test")
