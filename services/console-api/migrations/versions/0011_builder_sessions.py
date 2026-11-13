"""Persist assisted Builder sessions and frozen action receipts, without rewriting drafts."""
import sqlalchemy as sa
from alembic import op

revision = "0011_builder_sessions"
down_revision = "0010_agent_revision"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_console_builder_session",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(128), nullable=False),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("pending_action_id", sa.String(64), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_t_console_builder_session_tenant_id", "t_console_builder_session", ["tenant_id"])
    op.create_table(
        "t_console_builder_action",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(128), nullable=False),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_digest", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("session_id", "request_id", name="uq_console_builder_request"),
    )
    op.create_index("ix_t_console_builder_action_session_id", "t_console_builder_action", ["session_id"])


def downgrade() -> None:
    op.drop_table("t_console_builder_action")
    op.drop_table("t_console_builder_session")
