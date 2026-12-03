from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.api.schemas import Description, Name, RequestModel, TimestampedResponse


class KnowledgeBaseResponse(TimestampedResponse):
    id: UUID
    name: str
    description: str


class KnowledgeBaseCreate(RequestModel):
    name: Name
    description: Description = ""


class KnowledgeBasePatch(RequestModel):
    model_config = {"json_schema_extra": {"minProperties": 1}}

    name: Name = Field(default_factory=str)
    description: Description = ""

    @model_validator(mode="after")
    def require_a_field(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("至少提供一个要更新的字段")
        return self


class FolderResponse(TimestampedResponse):
    id: UUID
    knowledge_base_id: UUID
    parent_folder_id: UUID | None
    name: str


class FolderCreate(RequestModel):
    parent_folder_id: UUID | None = None
    name: Name


class FolderRename(RequestModel):
    name: Name


class DocumentResponse(TimestampedResponse):
    id: UUID
    knowledge_base_id: UUID
    folder_id: UUID | None
    name: str
    original_filename: str
    kind: Literal["pdf", "word", "powerpoint", "markdown", "text", "video"]
    media_type: str
    size_bytes: int
    source: Literal["upload", "article_import"]
    # Version publication and processing are introduced in P1.
    processing_status: Literal["pending", "running", "ready", "failed"] = "pending"
    published_version_id: UUID | None = None
    latest_job_id: UUID | None = None
