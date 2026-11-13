"""cg_skill_sandbox：Skill 沙箱试跑审计（F3，append-only；与 S9 状态机分离）。

纯增量：不改写、不删除既有表与行；本表不参与 Skill 版本状态判定。

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-13 11:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cg_skill_sandbox",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("tenant", sa.String(64), nullable=False, server_default="default"),
        sa.Column("actor", sa.String(256), nullable=False, server_default=""),
        sa.Column("operator", sa.String(256), nullable=False, server_default=""),
        sa.Column("mode", sa.String(16), nullable=False, server_default="instructional"),
        sa.Column("entrypoint", sa.String(256), nullable=True),
        sa.Column("sample_input_digest", sa.String(64), nullable=True),
        sa.Column("output_digest", sa.String(64), nullable=True),
        sa.Column("output_preview", sa.JSON(), nullable=False),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("timed_out", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("duration_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_cg_skill_sandbox_skill", "cg_skill_sandbox", ["name", "version", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_cg_skill_sandbox_skill", table_name="cg_skill_sandbox")
    op.drop_table("cg_skill_sandbox")
