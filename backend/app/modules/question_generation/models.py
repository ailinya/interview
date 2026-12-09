from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, JSON, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base
from app.modules.jobs import models as job_models  # noqa: F401


class QuestionGeneration(Base):
    __tablename__ = "question_generations"

    id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    configuration: Mapped[dict] = mapped_column(JSON)
    model: Mapped[str] = mapped_column(String(120))
    prompt_version: Mapped[str] = mapped_column(String(40))


class GeneratedQuestion(Base):
    __tablename__ = "generated_questions"
    __table_args__ = (
        UniqueConstraint("generation_id", "position", name="uq_generated_questions_generation_position"),
        CheckConstraint("position > 0", name="ck_generated_questions_position"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    generation_id: Mapped[UUID] = mapped_column(ForeignKey("question_generations.id", ondelete="CASCADE"))
    position: Mapped[int]
    content: Mapped[dict] = mapped_column(JSON)
