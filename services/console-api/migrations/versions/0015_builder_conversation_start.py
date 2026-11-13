"""Bind the human's initial intent atomically to an automatically allocated session."""
import sqlalchemy as sa
from alembic import op

revision = "0015_builder_conversation_start"
down_revision = "0014_builder_quality_bookmarks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("t_console_builder_session", sa.Column("startup_request_id", sa.String(36), nullable=True))
    op.add_column("t_console_builder_session", sa.Column("startup_message", sa.Text(), nullable=True))
    op.add_column("t_console_builder_session", sa.Column("startup_input_digest", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("t_console_builder_session") as batch:
        for field in ("startup_input_digest", "startup_message", "startup_request_id"):
            batch.drop_column(field)
