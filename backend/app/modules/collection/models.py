from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, JSON,
    String, Text, UniqueConstraint, Uuid, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.database.base import Base
from app.modules.jobs.models import Job


class CollectionTask(Base):
    __tablename__ = "collection_tasks"
    __table_args__ = (
        UniqueConstraint("id", "owner_id", name="uq_collection_tasks_id_owner"),
        CheckConstraint(
            "result_status IN ('complete', 'partial', 'empty')",
            name="ck_collection_tasks_result",
        ),
        CheckConstraint(
            "material_count >= 0 AND failed_source_count >= 0 AND tool_sequence >= 0",
            name="ck_collection_tasks_counts",
        ),
        Index("ix_collection_tasks_owner_created", "owner_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), unique=True)
    job: Mapped[Job] = relationship(lazy="joined")
    input: Mapped[dict] = mapped_column(JSON)
    result_status: Mapped[str | None] = mapped_column(String(16))
    material_count: Mapped[int] = mapped_column(default=0)
    failed_source_count: Mapped[int] = mapped_column(default=0)
    tool_sequence: Mapped[int] = mapped_column(default=0)
    retryable: Mapped[bool] = mapped_column(default=False)
    coverage_gaps: Mapped[list[str]] = mapped_column(JSON, default=list)
    planning_failure: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    finalized_attempt: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CollectionSearch(Base):
    __tablename__ = "collection_searches"

    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("collection_tasks.id", ondelete="CASCADE"), primary_key=True,
    )
    query_key: Mapped[str] = mapped_column(String(300), primary_key=True)
    query: Mapped[str] = mapped_column(String(300))
    result: Mapped[list[dict] | None] = mapped_column(JSON(none_as_null=True))
    failure: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    last_attempt: Mapped[int | None]
    call_count: Mapped[int] = mapped_column(default=0)


class CollectionCandidate(Base):
    __tablename__ = "collection_candidates"
    __table_args__ = (
        UniqueConstraint("task_id", "url_key", name="uq_collection_candidates_task_url"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("collection_tasks.id", ondelete="CASCADE"))
    url_key: Mapped[str] = mapped_column(String(64))
    normalized_url: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    source_name: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str | None] = mapped_column(String(255))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    search_queries: Mapped[list[str]] = mapped_column(JSON, default=list)
    body_text: Mapped[str | None] = mapped_column(Text)
    body_key: Mapped[str | None] = mapped_column(String(64))
    fetch_failure: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    fetch_attempt: Mapped[int | None]
    fetch_count: Mapped[int] = mapped_column(default=0)
    screen_failure: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    screen_result: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    screen_attempt: Mapped[int | None]
    screen_count: Mapped[int] = mapped_column(default=0)
    selected: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CollectedMaterial(Base):
    __tablename__ = "collected_materials"
    __table_args__ = (
        UniqueConstraint("owner_id", "url_key", name="uq_collected_materials_owner_url"),
        UniqueConstraint("id", "owner_id", name="uq_collected_materials_id_owner"),
        Index("ix_collected_materials_owner_collected", "owner_id", "collected_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    url_key: Mapped[str] = mapped_column(String(64))
    source_url: Mapped[str] = mapped_column(Text)
    source_name: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str] = mapped_column(Text)
    body_text: Mapped[str] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSON)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    favorite: Mapped[bool] = mapped_column(default=False)


class CollectionTaskMaterial(Base):
    __tablename__ = "collection_task_materials"
    __table_args__ = (
        ForeignKeyConstraint(
            ["task_id", "owner_id"], ["collection_tasks.id", "collection_tasks.owner_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["material_id", "owner_id"], ["collected_materials.id", "collected_materials.owner_id"],
            ondelete="CASCADE",
        ),
    )

    task_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    material_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(Uuid)


class CollectionToolCall(Base):
    __tablename__ = "collection_tool_calls"
    __table_args__ = (
        UniqueConstraint("task_id", "sequence", name="uq_collection_tool_calls_task_sequence"),
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed') AND sequence > 0 AND elapsed_ms >= 0",
            name="ck_collection_tool_calls_state",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("collection_tasks.id", ondelete="CASCADE"))
    sequence: Mapped[int]
    tool_name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="running")
    elapsed_ms: Mapped[int | None]
    source_url: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(String(2000))
    failure: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
