"""Persist knowledge chat sessions, turns, and evidence."""

import sqlalchemy as sa
from alembic import op

revision = "20261202_03"
down_revision = "20261202_02"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("history_revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_chat_sessions_owner_created", "chat_sessions", ["owner_id", "created_at", "id"]
    )
    op.create_table(
        "chat_turns",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("session_id", sa.Uuid(), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("question_message_id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column("allow_web", sa.Boolean(), nullable=False),
        sa.Column("answer_message_id", sa.Uuid()),
        sa.Column("answer_content", sa.Text()),
        sa.Column("evidence_status", sa.String(16)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("session_id", "sequence", name="uq_chat_turns_session_sequence"),
        sa.UniqueConstraint("job_id", name="uq_chat_turns_job"),
        sa.CheckConstraint("sequence > 0", name="ck_chat_turns_sequence"),
        sa.CheckConstraint(
            "evidence_status IN ('supported', 'insufficient', 'not_needed')",
            name="ck_chat_turns_evidence_status",
        ),
        sa.CheckConstraint(
            "(answer_message_id IS NULL AND answer_content IS NULL AND evidence_status IS NULL) "
            "OR (answer_message_id IS NOT NULL AND answer_content IS NOT NULL "
            "AND evidence_status IS NOT NULL)",
            name="ck_chat_turns_answer_complete",
        ),
    )
    op.create_table(
        "chat_citations",
        sa.Column("turn_id", sa.Uuid(), sa.ForeignKey("chat_turns.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_table(
        "chat_retrieval_records",
        sa.Column("turn_id", sa.Uuid(), sa.ForeignKey("chat_turns.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("attempt", sa.Integer(), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("chat_retrieval_records")
    op.drop_table("chat_citations")
    op.drop_table("chat_turns")
    op.drop_table("chat_sessions")
