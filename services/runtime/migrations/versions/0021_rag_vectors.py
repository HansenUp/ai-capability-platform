"""Persist immutable local synthetic numeric vector index beside TXT index."""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("t_rag_document", sa.Column("vector_index", sa.JSON(), nullable=True))
    op.add_column("t_rag_document", sa.Column("vector_digest", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("t_rag_document", "vector_digest")
    op.drop_column("t_rag_document", "vector_index")
