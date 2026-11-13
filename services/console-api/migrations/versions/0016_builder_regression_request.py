"""Keep the original regression request reference before its remote dispatch."""
import sqlalchemy as sa
from alembic import op

revision = "0016_builder_regression_request"
down_revision = "0015_builder_conversation_start"
branch_labels = None
depends_on = None

FIELDS = (
    ("last_regression_request_id", sa.String(36)),
    ("last_regression_request_digest", sa.String(64)),
    ("last_regression_request_body", sa.JSON()),
    ("last_regression_request_resolved_id", sa.String(36)),
)


def upgrade() -> None:
    for name, column_type in FIELDS:
        op.add_column("t_console_builder_session", sa.Column(name, column_type, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("t_console_builder_session") as batch:
        for name, _ in reversed(FIELDS):
            batch.drop_column(name)
