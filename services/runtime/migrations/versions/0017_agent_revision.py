"""Guard draft updates and publication with an optimistic snapshot revision.

Historical snapshot content is unchanged; existing rows begin at revision 1.
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("t_agent_version", sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    with op.batch_alter_table("t_agent_version") as batch:
        batch.drop_column("revision")
