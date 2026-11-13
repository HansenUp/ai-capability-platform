"""Immutable local pretrained embedding indexes, preserving v1/v2 documents."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("t_rag_document", sa.Column("neural_index", sa.JSON(), nullable=True))
    op.add_column("t_rag_document", sa.Column("neural_digest", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("t_rag_document", "neural_digest")
    op.drop_column("t_rag_document", "neural_index")
