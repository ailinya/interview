"""Persist one submitted answer per interview question."""

from alembic import op
import sqlalchemy as sa


revision = "20261209_03"
down_revision = "20261209_02"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("interviews", sa.Column("finish_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint(
        "uq_interview_questions_interview_id", "interview_question_snapshots", ["interview_id", "id"],
    )
    op.create_table(
        "interview_answers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("interview_id", sa.Uuid(), nullable=False),
        sa.Column("interview_question_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("audio_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("text_source", sa.String(16), nullable=True),
        sa.Column("transcription_job_id", sa.Uuid(), nullable=True),
        sa.Column("failure", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["interview_id", "interview_question_id"],
            ["interview_question_snapshots.interview_id", "interview_question_snapshots.id"],
            name="fk_interview_answers_question", ondelete="CASCADE",
        ),
        sa.UniqueConstraint("interview_id", "interview_question_id", name="uq_interview_answers_question"),
        sa.CheckConstraint(
            "(mode = 'text' AND audio_id IS NULL) OR (mode = 'audio' AND audio_id IS NOT NULL)",
            name="ck_interview_answers_mode",
        ),
        sa.CheckConstraint(
            "status IN ('ready', 'transcription_pending', 'transcribing', 'transcription_failed')",
            name="ck_interview_answers_status",
        ),
        sa.CheckConstraint("text_source IN ('typed', 'asr', 'corrected')", name="ck_interview_answers_text_source"),
    )


def downgrade():
    op.drop_table("interview_answers")
    op.drop_constraint("uq_interview_questions_interview_id", "interview_question_snapshots", type_="unique")
    op.drop_column("interviews", "finish_requested_at")
