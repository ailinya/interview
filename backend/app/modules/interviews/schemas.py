from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import UploadFile
from pydantic import AfterValidator, Field

from app.api.schemas import Name, RequestModel, ResponseModel, TimestampedResponse, without_nul
from app.modules.documents.schemas import JobFailure
from app.modules.question_generation.schemas import Difficulty, PromptText, QuestionIds, QuestionType, unique_ids


InterviewStatus = Literal["in_progress", "awaiting_transcripts", "evaluating", "completed", "evaluation_failed"]
GeneratedSelection = Annotated[
    list[UUID], Field(min_length=1, max_length=30, json_schema_extra={"uniqueItems": True}),
    AfterValidator(unique_ids),
]


class FromSet(RequestModel):
    source_type: Literal["question_set"]
    question_set_id: UUID


class FromGeneration(RequestModel):
    source_type: Literal["generation"]
    generation_id: UUID
    question_ids: GeneratedSelection = Field(default_factory=list)


class FromSavedQuestions(RequestModel):
    source_type: Literal["saved_questions"]
    question_ids: QuestionIds


InterviewCreate = Annotated[FromSet | FromGeneration | FromSavedQuestions, Field(discriminator="source_type")]


class InterviewSummary(TimestampedResponse):
    id: UUID
    title: Name
    question_set_id: UUID | None
    status: InterviewStatus
    question_count: int = Field(ge=1)
    answered_count: int = Field(ge=0)


class InterviewQuestion(ResponseModel):
    id: UUID
    source_question_id: UUID
    position: int = Field(ge=1)
    prompt: PromptText
    question_type: QuestionType
    difficulty: Difficulty


class TextAnswer(RequestModel):
    mode: Literal["text"]
    text: Annotated[str, Field(min_length=1, max_length=30000, pattern=r"\S"), AfterValidator(without_nul)]


class AudioAnswer(RequestModel):
    mode: Literal["audio"]
    audio_id: UUID


class AudioUpload(RequestModel):
    interview_id: UUID
    interview_question_id: UUID
    file: UploadFile


class AudioRecording(ResponseModel):
    id: UUID
    interview_id: UUID
    interview_question_id: UUID
    media_type: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)
    expires_at: datetime | None


AnswerCreate = Annotated[TextAnswer | AudioAnswer, Field(discriminator="mode")]


class InterviewAnswer(ResponseModel):
    id: UUID
    interview_question_id: UUID
    mode: Literal["text", "audio"]
    audio_id: UUID | None
    status: Literal["ready", "transcription_pending", "transcribing", "transcription_failed"]
    text: str | None
    text_source: Literal["typed", "asr", "corrected"] | None
    transcription_job_id: UUID | None
    failure: JobFailure | None
    submitted_at: datetime
    updated_at: datetime


class InterviewDetail(InterviewSummary):
    current_question_id: UUID | None
    questions: list[InterviewQuestion] = Field(min_length=1)
    answers: list[InterviewAnswer]
    finish_requested_at: datetime | None
    evaluation_id: UUID | None
