from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, StrictBool, field_validator

from app.api.schemas import RequestModel, ResponseModel, without_nul
from app.modules.collection.web import normalize_url
from app.modules.documents.schemas import JobFailure, JobStatus
from app.modules.jobs.service import JobError


class UrlCollection(RequestModel):
    input_type: Literal["url"]
    url: str = Field(max_length=2048, pattern=r"^https?://", json_schema_extra={"format": "uri"})

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        try:
            normalize_url(value)
        except JobError:
            raise ValueError("仅可提交公开的 HTTP(S) 网页地址") from None
        return value


class KeywordCollection(RequestModel):
    input_type: Literal["keywords"]
    keywords: Annotated[str, Field(min_length=1, max_length=500, pattern=r"\S"), AfterValidator(without_nul)]


class GoalCollection(RequestModel):
    input_type: Literal["goal"]
    goal: Annotated[str, Field(min_length=1, max_length=4000, pattern=r"\S"), AfterValidator(without_nul)]


CollectionCreate = UrlCollection | KeywordCollection | GoalCollection


class CollectionTaskResponse(ResponseModel):
    id: UUID
    input: CollectionCreate
    status: JobStatus
    result_status: Literal["complete", "partial", "empty"] | None
    material_count: int
    failed_source_count: int
    failure: JobFailure | None
    created_at: datetime
    updated_at: datetime


class ToolCallResponse(ResponseModel):
    id: UUID
    sequence: int
    tool_name: str
    status: Literal["running", "succeeded", "failed"]
    elapsed_ms: int | None
    source_url: str | None
    summary: str | None
    failure: JobFailure | None
    started_at: datetime


class MaterialSummary(ResponseModel):
    id: UUID
    source_url: str
    source_name: str | None
    title: str
    summary: str
    tags: list[str]
    published_at: datetime | None
    collected_at: datetime
    favorite: bool


class MaterialResponse(MaterialSummary):
    body_text: str


class FavoritePatch(RequestModel):
    favorite: StrictBool
