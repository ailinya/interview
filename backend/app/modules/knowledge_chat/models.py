from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.database.base import Base
from app.modules.jobs.models import Job


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(120))
    history_revision: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_chat_sessions_owner_created", "owner_id", "created_at", "id"),)


class ChatTurn(Base):
    __tablename__ = "chat_turns"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    job_id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    sequence: Mapped[int] = mapped_column()
    question_message_id: Mapped[UUID] = mapped_column(Uuid, default=uuid4)
    question: Mapped[str] = mapped_column(Text)
    scope: Mapped[dict] = mapped_column(JSON)
    allow_web: Mapped[bool] = mapped_column()
    answer_message_id: Mapped[UUID | None] = mapped_column(Uuid)
    answer_content: Mapped[str | None] = mapped_column(Text)
    evidence_status: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    job: Mapped[Job] = relationship(lazy="selectin")
    citations: Mapped[list["ChatCitation"]] = relationship(
        order_by="ChatCitation.position", lazy="selectin",
    )
    retrieval_records: Mapped[list["ChatRetrievalRecord"]] = relationship(lazy="selectin")

    __table_args__ = (
        UniqueConstraint("session_id", "sequence", name="uq_chat_turns_session_sequence"),
        UniqueConstraint("job_id", name="uq_chat_turns_job"),
        CheckConstraint("sequence > 0", name="ck_chat_turns_sequence"),
        CheckConstraint(
            "evidence_status IN ('supported', 'insufficient', 'not_needed')",
            name="ck_chat_turns_evidence_status",
        ),
        CheckConstraint(
            "(answer_message_id IS NULL AND answer_content IS NULL AND evidence_status IS NULL) "
            "OR (answer_message_id IS NOT NULL AND answer_content IS NOT NULL "
            "AND evidence_status IS NOT NULL)",
            name="ck_chat_turns_answer_complete",
        ),
    )


class ChatCitation(Base):
    __tablename__ = "chat_citations"

    turn_id: Mapped[UUID] = mapped_column(
        ForeignKey("chat_turns.id", ondelete="CASCADE"), primary_key=True,
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


class ChatRetrievalRecord(Base):
    __tablename__ = "chat_retrieval_records"

    turn_id: Mapped[UUID] = mapped_column(
        ForeignKey("chat_turns.id", ondelete="CASCADE"), primary_key=True,
    )
    attempt: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)
