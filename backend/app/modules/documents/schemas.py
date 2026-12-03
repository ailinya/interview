from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.api.schemas import ResponseModel


JobStatus = Literal["pending", "running", "succeeded", "failed", "cancelled"]
IndexStage = Literal[
    "queued", "parse", "chunk", "embed", "vector_index", "text_index", "publish"
]


class DocumentSubmission(ResponseModel):
    document_id: UUID
    job_id: UUID


class DocumentUrl(ResponseModel):
    url: str


class DocumentTextPreview(ResponseModel):
    text: str
    truncated: bool


class CitationPreviewBox(ResponseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)


class CitationPreviewLocation(ResponseModel):
    excerpt: str
    page_number: int | None = Field(default=None, ge=1)
    heading_path: list[str] | None = None
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    boxes: list[CitationPreviewBox] | None = None


class CitationUrlPreview(DocumentUrl):
    citation: CitationPreviewLocation


class CitationTextPreview(DocumentTextPreview):
    citation: CitationPreviewLocation


class JobFailure(ResponseModel):
    code: str
    message: str
    retryable: bool


class DocumentJobResponse(ResponseModel):
    id: UUID
    document_id: UUID
    status: JobStatus
    stage: IndexStage
    progress_percent: int | None = Field(ge=0, le=100)
    attempt: int = Field(ge=1)
    failure: JobFailure | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @field_validator("created_at", "started_at", "finished_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(timezone.utc) if value else None

    @classmethod
    def from_job(cls, job):
        return cls(
            id=job.id,
            document_id=job.payload["document_id"],
            status=job.status,
            stage=job.stage,
            progress_percent=job.progress,
            attempt=job.attempt,
            failure=job.failure,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )
