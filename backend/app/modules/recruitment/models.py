from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, JSON, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base
from app.modules.jobs import models as job_models  # noqa: F401


class Position(Base):
    __tablename__ = "interview_positions"
    __table_args__ = (
        UniqueConstraint("id", "owner_id", name="uq_interview_positions_owner"),
        CheckConstraint("status IN ('not_started', 'started', 'ended')", name="ck_interview_positions_status"),
        CheckConstraint("headcount > 0", name="ck_interview_positions_headcount"),
        Index("ix_interview_positions_owner_created", "owner_id", "created_at", "id"),
        Index("ix_interview_positions_owner_status", "owner_id", "status", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    requirements: Mapped[str] = mapped_column(Text)
    responsibilities: Mapped[str] = mapped_column(Text)
    headcount: Mapped[int]
    status: Mapped[str] = mapped_column(String(16), server_default="not_started")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Candidate(Base):
    __tablename__ = "interview_candidates"
    __table_args__ = (
        ForeignKeyConstraint(
            ["position_id", "owner_id"], ["interview_positions.id", "interview_positions.owner_id"],
            ondelete="CASCADE", name="fk_interview_candidates_position_owner",
        ),
        Index("ix_interview_candidates_owner_created", "owner_id", "created_at", "id"),
        Index("ix_interview_candidates_position_created", "owner_id", "position_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid)
    position_id: Mapped[UUID] = mapped_column(Uuid)
    parse_job_id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254))
    file_name: Mapped[str] = mapped_column(String(255))
    file_size: Mapped[int]
    media_type: Mapped[str] = mapped_column(String(128))
    object_key: Mapped[str] = mapped_column(String(255))
    resume_text: Mapped[str | None] = mapped_column(Text, deferred=True)
    resume_blocks: Mapped[list[dict] | None] = mapped_column(JSON(none_as_null=True), deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
