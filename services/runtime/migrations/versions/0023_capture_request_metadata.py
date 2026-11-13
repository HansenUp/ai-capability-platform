"""Keep original capture request metadata for opt-in independently bound recovery."""
import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("t_quality_capture", sa.Column("request_metadata", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("t_quality_capture", "request_metadata")
