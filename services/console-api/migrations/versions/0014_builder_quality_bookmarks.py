"""Retain verified quality references; Runtime owns operations and their states."""
import sqlalchemy as sa
from alembic import op

revision = "0014_builder_quality_bookmarks"
down_revision = "0013_builder_debug_bookmark"
branch_labels = None
depends_on = None

FIELDS = ("last_capture_request_id", "last_dataset_id", "last_regression_id")


def upgrade() -> None:
    for field in FIELDS:
        op.add_column("t_console_builder_session", sa.Column(field, sa.String(36), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("t_console_builder_session") as batch:
        for field in reversed(FIELDS):
            batch.drop_column(field)
