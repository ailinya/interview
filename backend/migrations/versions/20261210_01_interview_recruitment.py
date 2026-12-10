"""Add interview positions and candidate resumes."""

from alembic import op
import sqlalchemy as sa


revision = "20261210_01"
down_revision = "20261209_05"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "interview_positions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("requirements", sa.Text(), nullable=False),
        sa.Column("responsibilities", sa.Text(), nullable=False),
        sa.Column("headcount", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), server_default="not_started", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("id", "owner_id", name="uq_interview_positions_owner"),
        sa.CheckConstraint("status IN ('not_started', 'started', 'ended')", name="ck_interview_positions_status"),
        sa.CheckConstraint("headcount > 0", name="ck_interview_positions_headcount"),
    )
    op.create_index("ix_interview_positions_owner_created", "interview_positions", ["owner_id", "created_at", "id"])
    op.create_index(
        "ix_interview_positions_owner_status", "interview_positions", ["owner_id", "status", "created_at", "id"],
    )
    op.create_table(
        "interview_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("position_id", sa.Uuid(), nullable=False),
        sa.Column("parse_job_id", sa.Uuid(), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("media_type", sa.String(128), nullable=False),
        sa.Column("object_key", sa.String(255), nullable=False),
        sa.Column("resume_text", sa.Text(), nullable=True),
        sa.Column("resume_blocks", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["position_id", "owner_id"], ["interview_positions.id", "interview_positions.owner_id"],
            ondelete="CASCADE", name="fk_interview_candidates_position_owner",
        ),
    )
    op.create_index("ix_interview_candidates_owner_created", "interview_candidates", ["owner_id", "created_at", "id"])
    op.create_index(
        "ix_interview_candidates_position_created", "interview_candidates", ["owner_id", "position_id", "created_at", "id"],
    )


def downgrade():
    op.drop_table("interview_candidates")
    op.drop_table("interview_positions")
