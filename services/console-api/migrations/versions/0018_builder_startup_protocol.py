"""Pin the original startup protocol before first dispatch; old NULL is legacy."""
import sqlalchemy as sa
from alembic import op

revision = "0018_builder_startup_protocol"
down_revision = "0017_builder_capture_request"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("t_console_builder_session", sa.Column("startup_planning_protocol", sa.String(64), nullable=True))
    op.add_column("t_console_builder_session", sa.Column("startup_planning_contract_digest", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("t_console_builder_session") as batch:
        batch.drop_column("startup_planning_contract_digest")
        batch.drop_column("startup_planning_protocol")
