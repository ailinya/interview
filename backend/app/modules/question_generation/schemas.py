from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, field_validator, model_validator

from app.api.schemas import Name, RequestModel, TimestampedResponse, without_nul
from app.modules.documents.schemas import JobFailure, JobStatus
from app.modules.knowledge_chat.schemas import DocumentCitation, DocumentScope, FolderScope, KnowledgeBaseScope, VideoCitation


Difficulty = Literal["easy", "medium", "hard"]
SourceType = Literal["knowledge_base", "folder", "document", "topic"]
PromptText = Annotated[str, Field(min_length=1, max_length=6000, pattern=r"\S"), AfterValidator(without_nul)]
QuestionType = Annotated[str, Field(min_length=1, max_length=80, pattern=r"\S"), AfterValidator(without_nul)]
ReferenceAnswer = Annotated[str, Field(min_length=1, max_length=12000, pattern=r"\S"), AfterValidator(without_nul)]
KnowledgePoint = Annotated[str, Field(max_length=120), AfterValidator(without_nul)]
QuestionCitation = Annotated[DocumentCitation | VideoCitation, Field(discriminator="source_type")]


class TopicSource(RequestModel):
    type: Literal["topic"]
    topic: Annotated[str, Field(min_length=1, max_length=300, pattern=r"\S"), AfterValidator(without_nul)]


QuestionSource = Annotated[TopicSource | KnowledgeBaseScope | FolderScope | DocumentScope, Field(discriminator="type")]
DirectedQuestionSource = Annotated[KnowledgeBaseScope | FolderScope | DocumentScope, Field(discriminator="type")]


class QuestionGenerationCreate(RequestModel):
    position_id: UUID
    candidate_id: UUID
    source: DirectedQuestionSource
    count: int = Field(ge=1, le=30, strict=True)
    difficulty: Difficulty
    focus: str = Field(default="", max_length=1000)
    instructions: str = Field(default="", max_length=4000)

    @field_validator("focus", "instructions")
    @classmethod
    def validate_option(cls, value: str) -> str:
        return without_nul(value)


class QuestionCriteria(RequestModel):
    name: Name
    description: Annotated[str, Field(min_length=1, max_length=2000, pattern=r"\S"), AfterValidator(without_nul)]


class QuestionText(RequestModel):
    prompt: PromptText
    question_type: QuestionType
    knowledge_points: list[KnowledgePoint]
    reference_answer: ReferenceAnswer
    grading_criteria: list[QuestionCriteria]


class QuestionContent(QuestionText):
    difficulty: Difficulty
    source: QuestionSource
    citations: list[QuestionCitation]


class Question(TimestampedResponse):
    id: UUID
    prompt: PromptText
    question_type: QuestionType
    difficulty: Difficulty
    knowledge_points: list[KnowledgePoint]
    reference_answer: ReferenceAnswer
    grading_criteria: list[QuestionCriteria]
    source: QuestionSource
    citations: list[QuestionCitation]


class QuestionGenerationStatus(TimestampedResponse):
    id: UUID
    status: JobStatus
    questions: list[Question]
    failure: JobFailure | None


class SavedQuestionCreate(RequestModel):
    question_id: UUID


class NonEmptyPatch(RequestModel):
    @model_validator(mode="after")
    def require_changes(self):
        if not self.model_fields_set or any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("至少提供一个非空的更新字段")
        return self


class SavedQuestionPatch(NonEmptyPatch):
    prompt: PromptText | None = None
    question_type: QuestionType | None = None
    difficulty: Difficulty | None = None
    knowledge_points: list[KnowledgePoint] | None = None
    reference_answer: ReferenceAnswer | None = None
    grading_criteria: list[QuestionCriteria] | None = None


def unique_ids(ids: list[UUID]) -> list[UUID]:
    if len(ids) != len(set(ids)):
        raise ValueError("题目不能重复")
    return ids


QuestionIds = Annotated[
    list[UUID], Field(min_length=1, max_length=100, json_schema_extra={"uniqueItems": True}),
    AfterValidator(unique_ids),
]


class QuestionSetCreate(RequestModel):
    name: Name
    question_ids: QuestionIds


class QuestionSetPatch(NonEmptyPatch):
    name: Name | None = None
    question_ids: QuestionIds | None = None


class QuestionSetSummary(TimestampedResponse):
    id: UUID
    name: Name
    question_count: int
    source: QuestionSource | None
    difficulty: Difficulty | None


class QuestionSetDetail(QuestionSetSummary):
    questions: list[Question]
