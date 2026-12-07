"""Add Markdown organization, immutable article versions and knowledge-base imports."""

from alembic import op
import sqlalchemy as sa


revision = "20261207_02"
down_revision = "20261207_01"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "organization_tasks",
        sa.Column("id", sa.Uuid(), sa.ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("configuration", sa.JSON(), nullable=False),
    )
    op.create_table(
        "organization_sources",
        sa.Column(
            "task_id", sa.Uuid(), sa.ForeignKey("organization_tasks.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("number", sa.Integer(), primary_key=True),
        sa.Column("material_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.UniqueConstraint("task_id", "material_id", name="uq_organization_source_material"),
        sa.CheckConstraint("number > 0", name="ck_organization_source_number"),
    )
    op.create_table(
        "articles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "task_id", sa.Uuid(), sa.ForeignKey("organization_tasks.id", ondelete="CASCADE"),
            nullable=False, unique=True,
        ),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("current_version_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_articles_owner_updated_id", "articles", ["owner_id", "updated_at", "id"])
    op.create_table(
        "article_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "article_id", sa.Uuid(), sa.ForeignKey("articles.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("markdown", sa.Text(), nullable=False),
        sa.Column("outline_data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("article_id", "version", name="uq_article_version_number"),
        sa.UniqueConstraint("article_id", "id", name="uq_article_version_id"),
        sa.CheckConstraint("version > 0", name="ck_article_version_number"),
    )
    op.create_foreign_key(
        "fk_article_current_version", "articles", "article_versions",
        ["id", "current_version_id"], ["article_id", "id"],
        deferrable=True, initially="DEFERRED",
    )
    op.create_table(
        "article_imports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "article_version_id", sa.Uuid(),
            sa.ForeignKey("article_versions.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("knowledge_base_id", sa.Uuid(), nullable=False),
        sa.Column("folder_id", sa.Uuid()),
        sa.Column(
            "document_id", sa.Uuid(), sa.ForeignKey("documents.id", ondelete="SET NULL"), unique=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "article_version_id", "knowledge_base_id", "folder_id",
            name="uq_article_import_target", postgresql_nulls_not_distinct=True,
        ),
    )


def downgrade():
    op.drop_table("article_imports")
    op.drop_constraint("fk_article_current_version", "articles", type_="foreignkey")
    op.drop_table("article_versions")
    op.drop_index("ix_articles_owner_updated_id", table_name="articles")
    op.drop_table("articles")
    op.drop_table("organization_sources")
    op.drop_table("organization_tasks")
