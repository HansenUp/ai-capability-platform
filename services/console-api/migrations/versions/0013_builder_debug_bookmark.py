"""Retain a debug attempt reference for same-session recovery after acknowledgement.

This is a bookmark only; the existing Runtime attempt remains authoritative.
"""
import sqlalchemy as sa
from alembic import op

revision = "0013_builder_debug_bookmark"
down_revision = "0012_builder_conversation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("t_console_builder_session", sa.Column("last_debug_attempt_id", sa.String(36), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("t_console_builder_session") as batch:
        batch.drop_column("last_debug_attempt_id")
