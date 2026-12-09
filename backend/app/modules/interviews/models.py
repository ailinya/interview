from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, JSON, String, Text, UniqueConstraint,
    func, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base
from app.modules.auth import models as auth_models  # noqa: F401
from app.modules.jobs import models as job_models  # noqa: F401


INTERVIEW_ADVANCE_KIND = "interview_advance"
EVALUATION_KIND = "interview_evaluation"


class Interview(Base):
    __tablename__ = "interviews"
    __table_args__ = (
        CheckConstraint(
            "status IN ('in_progress', 'awaiting_transcripts', 'evaluating', "
            "'completed', 'evaluation_failed')",
            name="ck_interviews_status",
        ),
        CheckConstraint("question_count > 0", name="ck_interviews_question_count"),
        Index("ix_interviews_owner_created_id", "owner_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(120))
    # Keep the original selection identifiable after a set or source question is removed.
    question_set_id: Mapped[UUID | None]
    generation_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(32), default="in_progress")
    question_count: Mapped[int]
    finish_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
    )

    @property
    def thread_id(self) -> str:
        return f"interview:{self.id}"

class InterviewQuestionSnapshot(Base):
    __tablename__ = "interview_question_snapshots"
    __table_args__ = (
        UniqueConstraint("interview_id", "position", name="uq_interview_questions_position"),
        UniqueConstraint("interview_id", "source_question_id", name="uq_interview_questions_source"),
        UniqueConstraint("interview_id", "id", name="uq_interview_questions_interview_id"),
        CheckConstraint("position > 0", name="ck_interview_questions_position"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    interview_id: Mapped[UUID] = mapped_column(ForeignKey("interviews.id", ondelete="CASCADE"))
    source_question_id: Mapped[UUID]
    position: Mapped[int]
    content: Mapped[dict] = mapped_column(JSON)


class InterviewAnswer(Base):
    __tablename__ = "interview_answers"
    __table_args__ = (
        ForeignKeyConstraint(
            ("interview_id", "interview_question_id"),
            ("interview_question_snapshots.interview_id", "interview_question_snapshots.id"),
            name="fk_interview_answers_question", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ("audio_id", "interview_id", "interview_question_id"),
            ("interview_audio.id", "interview_audio.interview_id", "interview_audio.interview_question_id"),
            name="fk_interview_answers_audio",
        ),
        UniqueConstraint("interview_id", "interview_question_id", name="uq_interview_answers_question"),
        CheckConstraint(
            "(mode = 'text' AND audio_id IS NULL) OR (mode = 'audio' AND audio_id IS NOT NULL)",
            name="ck_interview_answers_mode",
        ),
        CheckConstraint(
            "status IN ('ready', 'transcription_pending', 'transcribing', 'transcription_failed')",
            name="ck_interview_answers_status",
        ),
        CheckConstraint("text_source IN ('typed', 'asr', 'corrected')", name="ck_interview_answers_text_source"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    interview_id: Mapped[UUID]
    interview_question_id: Mapped[UUID]
    mode: Mapped[str] = mapped_column(String(8))
    audio_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(32))
    text: Mapped[str | None] = mapped_column(Text)
    text_source: Mapped[str | None] = mapped_column(String(16))
    transcription_job_id: Mapped[UUID | None]
    failure: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), onupdate=func.now())


class InterviewAudio(Base):
    __tablename__ = "interview_audio"
    __table_args__ = (
        ForeignKeyConstraint(
            ("interview_id", "interview_question_id"),
            ("interview_question_snapshots.interview_id", "interview_question_snapshots.id"),
            name="fk_interview_audio_question", ondelete="CASCADE",
        ),
        UniqueConstraint("id", "interview_id", "interview_question_id", name="uq_interview_audio_question"),
        CheckConstraint("size_bytes > 0 AND duration_ms > 0", name="ck_interview_audio_extent"),
        CheckConstraint(
            "(submitted_at IS NULL AND expires_at IS NOT NULL) OR "
            "(submitted_at IS NOT NULL AND expires_at IS NULL AND ready_at IS NOT NULL)",
            name="ck_interview_audio_lifecycle",
        ),
        Index("ix_interview_audio_expires_id", "expires_at", "id", postgresql_where=text("submitted_at IS NULL")),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    interview_id: Mapped[UUID]
    interview_question_id: Mapped[UUID]
    object_key: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int]
    duration_ms: Mapped[int]
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InterviewEvaluation(Base):
    __tablename__ = "interview_evaluations"

    id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    interview_id: Mapped[UUID] = mapped_column(ForeignKey("interviews.id", ondelete="CASCADE"), unique=True)
    frozen_input: Mapped[dict] = mapped_column(JSON)
    report: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
