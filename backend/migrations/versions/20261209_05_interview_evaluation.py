"""Persist one evaluation and its frozen input per interview."""

from alembic import op
import sqlalchemy as sa


revision = "20261209_05"
down_revision = "20261209_04"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "interview_evaluations",
        sa.Column("id", sa.Uuid(), sa.ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column(
            "interview_id", sa.Uuid(), sa.ForeignKey("interviews.id", ondelete="CASCADE"),
            nullable=False, unique=True,
        ),
        sa.Column("frozen_input", sa.JSON(), nullable=False),
        sa.Column("report", sa.JSON(none_as_null=True), nullable=True),
    )


def downgrade():
    op.drop_table("interview_evaluations")
