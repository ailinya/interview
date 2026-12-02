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
