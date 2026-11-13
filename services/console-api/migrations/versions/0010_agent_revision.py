"""Prevent stale Console draft writes/publication from mislabelling a snapshot.

Backfill revision metadata only; historical configuration is never rewritten.
"""

import sqlalchemy as sa
from alembic import op

revision = "0010_agent_revision"
down_revision = "0009_recovery_drills"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("t_console_agent_version", sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    with op.batch_alter_table("t_console_agent_version") as batch:
        batch.drop_column("revision")
