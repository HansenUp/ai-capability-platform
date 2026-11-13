"""Reserve original capture metadata before remote dispatch; old bookmarks stay intact."""
import sqlalchemy as sa
from alembic import op

revision = "0017_builder_capture_request"
down_revision = "0016_builder_regression_request"
branch_labels = None
depends_on = None

FIELDS = (
    ("last_capture_intent_request_id", sa.String(36)),
    ("last_capture_intent_digest", sa.String(64)),
    ("last_capture_intent_body", sa.JSON()),
    ("last_capture_intent_resolved_id", sa.String(36)),
)


def upgrade() -> None:
    for name, column_type in FIELDS:
        op.add_column("t_console_builder_session", sa.Column(name, column_type, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("t_console_builder_session") as batch:
        for name, _ in reversed(FIELDS):
            batch.drop_column(name)
