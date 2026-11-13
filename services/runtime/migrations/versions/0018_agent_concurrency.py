"""Persistent tenant/Agent admission guards and immutable per-Run limits."""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_run_tenant_agent_state", "t_run", ["tenant_id", "agent_id", "state"])
    op.create_table(
        "t_agent_concurrency_guard",
        sa.Column("tenant_id", sa.String(64), primary_key=True),
        sa.Column("agent_id", sa.String(64), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "t_run_concurrency_policy",
        sa.Column("run_id", sa.String(40), primary_key=True),
        sa.Column("max_concurrent_runs", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_index("ix_run_tenant_agent_state", table_name="t_run")
    op.drop_table("t_run_concurrency_policy")
    op.drop_table("t_agent_concurrency_guard")
