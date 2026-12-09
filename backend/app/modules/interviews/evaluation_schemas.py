from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from app.api.schemas import ResponseModel, without_nul
from app.modules.documents.schemas import JobFailure, JobStatus
from app.modules.question_generation.schemas import QuestionCitation


Score = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False, strict=True)]
EvaluationText = Annotated[str, Field(min_length=1, max_length=12000, pattern=r"\S"), AfterValidator(without_nul)]
PointText = Annotated[str, Field(min_length=1, max_length=1000, pattern=r"\S"), AfterValidator(without_nul)]


class ScoreDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accuracy: Score
    completeness: Score
    clarity: Score


class AnswerScore(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel, populate_by_name=True)
    score_detail: ScoreDetail
    rationale: EvaluationText
    mastered_points: list[PointText] = Field(max_length=30)
    missing_points: list[PointText] = Field(max_length=30)
    suggestions: list[PointText] = Field(max_length=30)


class AnswerEvaluation(AnswerScore):
    interview_question_id: UUID
    answer_id: UUID
    score: Score
    citations: list[QuestionCitation]


class InterviewReport(ResponseModel):
    overall_score: Score
    summary: EvaluationText
    score_detail: ScoreDetail
    suggestions: list[str]
    answers: list[AnswerEvaluation] = Field(min_length=1)


class EvaluationStatus(ResponseModel):
    id: UUID
    interview_id: UUID
    status: JobStatus
    report: InterviewReport | None
    failure: JobFailure | None
    updated_at: datetime

    @field_validator("updated_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        return value.astimezone(timezone.utc)
