"""Persist authorized interview recordings and answer bindings."""

from alembic import op
import sqlalchemy as sa


revision = "20261209_04"
down_revision = "20261209_03"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "interview_audio",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("interview_id", sa.Uuid(), nullable=False),
        sa.Column("interview_question_id", sa.Uuid(), nullable=False),
        sa.Column("object_key", sa.String(255), nullable=False, unique=True),
        sa.Column("content_type", sa.String(255), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["interview_id", "interview_question_id"],
            ["interview_question_snapshots.interview_id", "interview_question_snapshots.id"],
            name="fk_interview_audio_question", ondelete="CASCADE",
        ),
        sa.UniqueConstraint("id", "interview_id", "interview_question_id", name="uq_interview_audio_question"),
        sa.CheckConstraint("size_bytes > 0 AND duration_ms > 0", name="ck_interview_audio_extent"),
        sa.CheckConstraint(
            "(submitted_at IS NULL AND expires_at IS NOT NULL) OR "
            "(submitted_at IS NOT NULL AND expires_at IS NULL AND ready_at IS NOT NULL)",
            name="ck_interview_audio_lifecycle",
        ),
    )
    op.create_index(
        "ix_interview_audio_expires_id", "interview_audio", ["expires_at", "id"],
        postgresql_where=sa.text("submitted_at IS NULL"),
    )
    op.create_foreign_key(
        "fk_interview_answers_audio", "interview_answers", "interview_audio",
        ["audio_id", "interview_id", "interview_question_id"], ["id", "interview_id", "interview_question_id"],
    )


def downgrade():
    op.drop_constraint("fk_interview_answers_audio", "interview_answers", type_="foreignkey")
    op.drop_table("interview_audio")
