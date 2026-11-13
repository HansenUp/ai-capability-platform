"""Console tenant quota and local governance groups."""

import sqlalchemy as sa
from alembic import op

revision = "0008_tenant_governance"
down_revision = "0007_lifecycle_batches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_console_tenant_governance",
        sa.Column("tenant_id", sa.String(64), primary_key=True),
        sa.Column("display_name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("max_agents", sa.Integer(), nullable=True),
        mysql_collate="utf8mb4_bin",
    )
    op.create_table(
        "t_console_governance_group",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("member_ids", sa.JSON(), nullable=False),
        sa.UniqueConstraint("tenant_id", "key", name="uq_console_governance_group"),
        mysql_collate="utf8mb4_bin",
    )


def downgrade() -> None:
    op.drop_table("t_console_governance_group")
    op.drop_table("t_console_tenant_governance")
