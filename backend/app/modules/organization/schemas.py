from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, field_validator, model_validator

from app.api.schemas import Name, RequestModel, ResponseModel, TimestampedResponse, without_nul
from app.modules.documents.schemas import JobFailure, JobStatus


def unique_ids(values: list[UUID]) -> list[UUID]:
    if len(set(values)) != len(values):
        raise ValueError("标识不能重复")
    return values


ArticleMarkdown = Annotated[str, Field(max_length=500_000), AfterValidator(without_nul)]
OrganizationNote = Annotated[str, Field(max_length=4000), AfterValidator(without_nul)]
OutlineItem = Annotated[str, Field(min_length=1, max_length=500), AfterValidator(without_nul)]


class OrganizationCreate(RequestModel):
    material_ids: Annotated[
        list[UUID], Field(min_length=1, max_length=100, json_schema_extra={"uniqueItems": True}),
        AfterValidator(unique_ids),
    ]
    title: Name | None = None
    instructions: OrganizationNote = ""
    focus: OrganizationNote = ""
    outline: list[OutlineItem] = Field(default_factory=list, max_length=50)


class OrganizationStatus(TimestampedResponse):
    id: UUID
    status: JobStatus
    article_id: UUID | None
    failure: JobFailure | None


class ArticleSummary(TimestampedResponse):
    id: UUID
    title: str
    summary: str
    current_version_id: UUID


class ArticleSource(ResponseModel):
    material_id: UUID
    title: str
    url: str


class ArticleDetail(ArticleSummary):
    markdown: str
    sources: list[ArticleSource]


class ArticleVersionSummary(ResponseModel):
    id: UUID
    article_id: UUID
    version: int
    title: str
    created_at: datetime


class ArticleVersionDetail(ArticleVersionSummary):
    summary: str
    markdown: str
    sources: list[ArticleSource]


class ArticlePatch(RequestModel):
    title: Name | None = None
    markdown: ArticleMarkdown | None = None

    @field_validator("title", "markdown")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("字段不能为 null")
        return value

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("至少提供标题或正文")
        return self


class ArticleImportRequest(RequestModel):
    article_version_id: UUID
    knowledge_base_id: UUID
    folder_id: UUID | None


class SelectedArticleDeletion(RequestModel):
    scope: Literal["selected"]
    article_ids: Annotated[
        list[UUID], Field(min_length=1, max_length=500, json_schema_extra={"uniqueItems": True}),
        AfterValidator(unique_ids),
    ]


class AllArticleDeletion(RequestModel):
    scope: Literal["all"]


ArticleDeletion = SelectedArticleDeletion | AllArticleDeletion


class ArticleDeletionResult(ResponseModel):
    deleted_count: int
