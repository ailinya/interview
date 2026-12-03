from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, AnyHttpUrl, Field, model_validator

from app.api.schemas import Name, RequestModel, ResponseModel, TimestampedResponse, without_nul


class ChatSessionCreate(RequestModel):
    title: Name = "新对话"


class ChatSessionResponse(TimestampedResponse):
    id: UUID
    title: Name


class KnowledgeBaseScope(RequestModel):
    type: Literal["knowledge_base"]
    knowledge_base_id: UUID


class FolderScope(RequestModel):
    type: Literal["folder"]
    folder_id: UUID


class DocumentScope(RequestModel):
    type: Literal["document"]
    document_id: UUID


KnowledgeScope = Annotated[
    KnowledgeBaseScope | FolderScope | DocumentScope, Field(discriminator="type")
]


class ChatTurnCreate(RequestModel):
    question: Annotated[
        str, Field(min_length=1, max_length=12000, pattern=r"\S"), AfterValidator(without_nul)
    ]
    scope: KnowledgeScope
    allow_web: bool = Field(default=False, strict=True)


class CitationFields(ResponseModel):
    id: UUID
    title: str = Field(min_length=1, max_length=255)
    excerpt: str = Field(max_length=4000)
    number: int | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)


class StoredCitation(CitationFields):
    document_id: UUID
    document_version_id: UUID
    chunk_id: UUID


class DocumentCitation(StoredCitation):
    source_type: Literal["document"]
    page_number: int | None = Field(ge=1)
    heading_path: list[str]


class VideoCitation(StoredCitation):
    source_type: Literal["video"]
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_time_range(self) -> Self:
        if self.end_ms <= self.start_ms:
            raise ValueError("引用结束时间必须晚于开始时间")
        return self


class WebCitation(CitationFields):
    source_type: Literal["web"]
    url: AnyHttpUrl


class JobFailure(ResponseModel):
    code: str = Field(max_length=80, pattern=r"^[A-Z][A-Z0-9_]*$")
    message: str = Field(min_length=1, max_length=1000)
    retryable: bool


class ChatAnswer(ResponseModel):
    message_id: UUID
    content: Annotated[str, Field(min_length=1), AfterValidator(without_nul)]
    evidence_status: Literal["supported", "insufficient", "not_needed"]
    citations: Annotated[
        list[Annotated[DocumentCitation | VideoCitation | WebCitation, Field(discriminator="source_type")]],
        Field(default_factory=list),
    ]


class ChatTurnResponse(ResponseModel):
    id: UUID
    session_id: UUID
    question_message_id: UUID
    question: str
    scope: KnowledgeScope
    allow_web: bool
    status: Literal["pending", "running", "succeeded", "failed", "cancelled"]
    answer: ChatAnswer | None
    failure: JobFailure | None
    created_at: datetime
    finished_at: datetime | None
