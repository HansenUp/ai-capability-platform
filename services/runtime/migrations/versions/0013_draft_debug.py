"""Persist isolated draft-debug snapshots, events and private synthetic cases."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_draft_debug_attempt",
        sa.Column("attempt_id", sa.String(36), primary_key=True),
        sa.Column("debug_id", sa.String(40), nullable=False, unique=True),
        sa.Column("scope_id", sa.String(64), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("source_agent", sa.String(64), nullable=False),
        sa.Column("source_version", sa.String(32), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("snapshot_digest", sa.String(64), nullable=False),
        sa.Column("input_text", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("acknowledged", sa.Boolean(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("execution_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_t_draft_debug_attempt_scope_id", "t_draft_debug_attempt", ["scope_id"])
    op.create_table(
        "t_draft_debug_event",
        sa.Column("debug_id", sa.String(40), primary_key=True),
        sa.Column("seq", sa.Integer(), primary_key=True),
        sa.Column("type", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "t_draft_debug_case",
        sa.Column("case_id", sa.String(36), primary_key=True),
        sa.Column("attempt_id", sa.String(36), nullable=False, unique=True),
        sa.Column("scope_id", sa.String(64), nullable=False),
        sa.Column("snapshot_digest", sa.String(64), nullable=False),
        sa.Column("label", sa.String(128), nullable=False),
        sa.Column("input_text", sa.Text(), nullable=False),
        sa.Column("output_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_t_draft_debug_case_scope_id", "t_draft_debug_case", ["scope_id"])


def downgrade() -> None:
    op.drop_index("ix_t_draft_debug_case_scope_id", table_name="t_draft_debug_case")
    op.drop_table("t_draft_debug_case")
    op.drop_table("t_draft_debug_event")
    op.drop_index("ix_t_draft_debug_attempt_scope_id", table_name="t_draft_debug_attempt")
    op.drop_table("t_draft_debug_attempt")
