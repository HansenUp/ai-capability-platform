"""Persistent explicit local lifecycle batches and unresolved Agent claims."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_lifecycle_batches"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_console_lifecycle_batch",
        sa.Column("batch_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_t_console_lifecycle_batch_tenant_id", "t_console_lifecycle_batch", ["tenant_id"])
    op.create_table(
        "t_console_lifecycle_claim",
        sa.Column("tenant_id", sa.String(64), primary_key=True),
        sa.Column("agent_id", sa.String(64), primary_key=True),
        sa.Column("claim_id", sa.String(80), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("t_console_lifecycle_claim")
    op.drop_index("ix_t_console_lifecycle_batch_tenant_id", "t_console_lifecycle_batch")
    op.drop_table("t_console_lifecycle_batch")
