from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
    JSON, String, Text, UniqueConstraint, Uuid, func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class OrganizationTask(Base):
    __tablename__ = "organization_tasks"

    id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    configuration: Mapped[dict] = mapped_column(JSON)


class OrganizationSource(Base):
    __tablename__ = "organization_sources"

    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization_tasks.id", ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    # A snapshot of the material survives changes to the collection record.
    material_id: Mapped[UUID] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("task_id", "material_id", name="uq_organization_source_material"),
        CheckConstraint("number > 0", name="ck_organization_source_number"),
    )


class Article(Base):
    __tablename__ = "articles"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization_tasks.id", ondelete="CASCADE"), unique=True
    )
    title: Mapped[str] = mapped_column(String(120))
    summary: Mapped[str] = mapped_column(Text)
    current_version_id: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        ForeignKeyConstraint(
            ("id", "current_version_id"), ("article_versions.article_id", "article_versions.id"),
            name="fk_article_current_version", use_alter=True, deferrable=True, initially="DEFERRED",
        ),
        Index("ix_articles_owner_updated_id", "owner_id", "updated_at", "id"),
    )


class ArticleVersion(Base):
    __tablename__ = "article_versions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    article_id: Mapped[UUID] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(120))
    summary: Mapped[str] = mapped_column(Text)
    markdown: Mapped[str] = mapped_column(Text)
    outline_data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("article_id", "version", name="uq_article_version_number"),
        UniqueConstraint("article_id", "id", name="uq_article_version_id"),
        CheckConstraint("version > 0", name="ck_article_version_number"),
    )


class ArticleImport(Base):
    __tablename__ = "article_imports"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    article_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("article_versions.id", ondelete="CASCADE")
    )
    knowledge_base_id: Mapped[UUID] = mapped_column(Uuid)
    folder_id: Mapped[UUID | None] = mapped_column(Uuid)
    document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), unique=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "article_version_id", "knowledge_base_id", "folder_id",
            name="uq_article_import_target", postgresql_nulls_not_distinct=True,
        ),
    )
