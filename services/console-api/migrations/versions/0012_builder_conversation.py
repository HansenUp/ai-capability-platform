"""Persist current-user natural-language planning inputs and receipts."""
import sqlalchemy as sa
from alembic import op

revision = "0012_builder_conversation"
down_revision = "0011_builder_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_console_builder_conversation_turn",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(128), nullable=False),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("input", sa.JSON(), nullable=False),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("session_id", "request_id", name="uq_console_builder_turn_request"),
    )
    op.create_index("ix_t_console_builder_conversation_turn_session_id", "t_console_builder_conversation_turn", ["session_id"])


def downgrade() -> None:
    op.drop_table("t_console_builder_conversation_turn")
