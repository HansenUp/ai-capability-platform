"""Persistent private captures and immutable quality dataset versions."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "t_quality_capture",
        sa.Column("capture_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("source_run_id", sa.String(40), nullable=False),
        sa.Column("source_binding", sa.JSON(), nullable=False),
        sa.Column("source_digest", sa.String(64), nullable=False),
        sa.Column("preview_digest", sa.String(64), nullable=False),
        sa.Column("redaction_policy_version", sa.String(64), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("input", sa.Text(), nullable=False),
        sa.Column("expected_output", sa.Text(), nullable=True),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "subject", "request_id", name="uq_quality_capture_request"),
    )
    op.create_table(
        "t_quality_dataset",
        sa.Column("dataset_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("capture_ids", sa.JSON(), nullable=False),
        sa.Column("dataset_digest", sa.String(64), nullable=True),
        sa.Column("frozen_cases", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "t_quality_dataset_operation",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.UniqueConstraint("tenant_id", "subject", "action", "request_id", name="uq_quality_dataset_request"),
    )

    op.create_table(
        "t_quality_regression",
        sa.Column("regression_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("agent_version", sa.String(32), nullable=False),
        sa.Column("dataset_id", sa.String(36), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("binding", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "subject", "request_id", name="uq_quality_regression_request"),
    )
    op.create_table(
        "t_quality_regression_child",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("regression_id", sa.String(36), nullable=False),
        sa.Column("case_id", sa.String(36), nullable=False),
        sa.Column("run_id", sa.String(40), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("binding_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("regression_id", "case_id", name="uq_quality_regression_case"),
        sa.UniqueConstraint("run_id", name="uq_quality_regression_run"),
    )
    op.create_index("ix_t_quality_regression_child_regression_id", "t_quality_regression_child", ["regression_id"])


def downgrade() -> None:
    op.drop_index("ix_t_quality_regression_child_regression_id", table_name="t_quality_regression_child")
    op.drop_table("t_quality_regression_child")
    op.drop_table("t_quality_regression")
    op.drop_table("t_quality_dataset_operation")
    op.drop_table("t_quality_dataset")
    op.drop_table("t_quality_capture")
