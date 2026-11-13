"""Persistent local synthetic recovery drill receipts."""

import sqlalchemy as sa
from alembic import op

revision = "0009_recovery_drills"
down_revision = "0008_tenant_governance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_console_recovery_drill",
        sa.Column("drill_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("active_slot", sa.String(8), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("t_console_recovery_drill")
