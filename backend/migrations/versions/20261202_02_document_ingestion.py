"""Add document versions, chunks, and request idempotency for P1."""

from alembic import op
from pgvector.sqlalchemy import Vector
import sqlalchemy as sa


revision = "20261202_02"
down_revision = "20261202_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column("documents", sa.Column("object_key", sa.String(255)))
    op.add_column(
        "documents",
        sa.Column(
            "processing_status", sa.String(16), nullable=False, server_default="pending"
        ),
    )
    op.add_column("documents", sa.Column("latest_job_id", sa.Uuid()))
    op.add_column("documents", sa.Column("published_version_id", sa.Uuid()))
    op.create_check_constraint(
        "ck_documents_processing_status",
        "documents",
        "processing_status IN ('pending', 'running', 'ready', 'failed')",
    )
    op.create_table(
        "document_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("parsed_sections", sa.JSON()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "document_id", "id", name="uq_document_versions_document_and_id"
        ),
    )
    op.create_index(
        "ix_document_versions_document_id", "document_versions", ["document_id"]
    )
    op.create_foreign_key(
        "fk_documents_published_version",
        "documents",
        "document_versions",
        ["id", "published_version_id"],
        ["document_id", "id"],
        deferrable=True,
        initially="DEFERRED",
    )
    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column(
            "knowledge_base_id",
            sa.Uuid(),
            sa.ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("page_number", sa.Integer()),
        sa.Column("heading_path", sa.JSON(), nullable=False),
        sa.Column("start_ms", sa.BigInteger()),
        sa.Column("end_ms", sa.BigInteger()),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.Column("embedding", Vector()),
        sa.ForeignKeyConstraint(
            ("document_id", "document_version_id"),
            ("document_versions.document_id", "document_versions.id"),
            name="fk_document_chunks_version",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "document_version_id",
            "chunk_index",
            name="uq_document_chunks_version_index",
        ),
        sa.CheckConstraint("chunk_index >= 0", name="ck_document_chunks_index"),
        sa.CheckConstraint("page_number >= 1", name="ck_document_chunks_page"),
        sa.CheckConstraint(
            "(start_ms IS NULL AND end_ms IS NULL) OR "
            "(start_ms IS NOT NULL AND end_ms IS NOT NULL AND start_ms >= 0 AND end_ms > start_ms)",
            name="ck_document_chunks_times",
        ),
    )
    op.create_index(
        "ix_document_chunks_document_id", "document_chunks", ["document_id"]
    )
    op.create_table(
        "request_idempotency",
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("operation", sa.String(80), primary_key=True),
        sa.Column("resource", sa.String(128), primary_key=True),
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_request_idempotency_expires_at", "request_idempotency", ["expires_at"]
    )


def downgrade() -> None:
    op.drop_table("request_idempotency")
    op.drop_table("document_chunks")
    op.drop_constraint(
        "fk_documents_published_version", "documents", type_="foreignkey"
    )
    op.drop_table("document_versions")
    op.drop_constraint("ck_documents_processing_status", "documents", type_="check")
    op.drop_column("documents", "published_version_id")
    op.drop_column("documents", "latest_job_id")
    op.drop_column("documents", "processing_status")
    op.drop_column("documents", "object_key")
