"""Persist interview sessions and their ordered question snapshots."""

from alembic import op
import sqlalchemy as sa


revision = "20261209_02"
down_revision = "20261209_01"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "interviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("question_set_id", sa.Uuid(), nullable=True),
        sa.Column("generation_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("question_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('in_progress', 'awaiting_transcripts', 'evaluating', "
            "'completed', 'evaluation_failed')",
            name="ck_interviews_status",
        ),
        sa.CheckConstraint("question_count > 0", name="ck_interviews_question_count"),
    )
    op.create_index("ix_interviews_owner_created_id", "interviews", ["owner_id", "created_at", "id"])
    op.create_table(
        "interview_question_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("interview_id", sa.Uuid(), sa.ForeignKey("interviews.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_question_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.UniqueConstraint("interview_id", "position", name="uq_interview_questions_position"),
        sa.UniqueConstraint("interview_id", "source_question_id", name="uq_interview_questions_source"),
        sa.CheckConstraint("position > 0", name="ck_interview_questions_position"),
    )


def downgrade():
    op.drop_table("interview_question_snapshots")
    op.drop_table("interviews")
