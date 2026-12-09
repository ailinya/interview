"""Persist question generations, saved questions and ordered question sets."""

from alembic import op
import sqlalchemy as sa


revision = "20261209_01"
down_revision = "20261207_02"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "question_generations",
        sa.Column("id", sa.Uuid(), sa.ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("prompt_version", sa.String(40), nullable=False),
    )
    op.create_table(
        "generated_questions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("generation_id", sa.Uuid(), sa.ForeignKey("question_generations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.UniqueConstraint("generation_id", "position", name="uq_generated_questions_generation_position"),
        sa.CheckConstraint("position > 0", name="ck_generated_questions_position"),
    )
    op.create_table(
        "saved_questions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("generated_question_id", sa.Uuid(), sa.ForeignKey("generated_questions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("owner_id", "generated_question_id", name="uq_saved_questions_owner_generated"),
    )
    op.create_index("ix_saved_questions_owner_updated_id", "saved_questions", ["owner_id", "updated_at", "id"])
    op.create_table(
        "question_sets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_question_sets_owner_updated_id", "question_sets", ["owner_id", "updated_at", "id"])
    op.create_table(
        "question_set_items",
        sa.Column("question_set_id", sa.Uuid(), sa.ForeignKey("question_sets.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("question_id", sa.Uuid(), sa.ForeignKey("saved_questions.id", ondelete="NO ACTION"), nullable=False),
        sa.UniqueConstraint("question_set_id", "question_id", name="uq_question_set_items_set_question"),
        sa.CheckConstraint("position > 0", name="ck_question_set_items_position"),
    )
    op.create_index("ix_question_set_items_question_id", "question_set_items", ["question_id"])


def downgrade():
    op.drop_table("question_set_items")
    op.drop_table("question_sets")
    op.drop_table("saved_questions")
    op.drop_table("generated_questions")
    op.drop_table("question_generations")
