from typing import Annotated, Literal
from uuid import UUID

from fastapi import UploadFile
from pydantic import AfterValidator, Field

from app.api.schemas import Name, RequestModel, ResponseModel, TimestampedResponse, without_nul
from app.modules.documents.schemas import JobFailure


PositionStatus = Literal["not_started", "started", "ended"]
ResumeParseStatus = Literal["queued", "running", "succeeded", "failed"]
PositionText = Annotated[
    str, Field(min_length=1, max_length=6000, pattern=r"\S"), AfterValidator(without_nul)
]
Email = Annotated[
    str, Field(max_length=254, pattern=r"^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+$"), AfterValidator(without_nul)
]


class PositionCreate(RequestModel):
    name: Name
    requirements: PositionText
    responsibilities: PositionText
    headcount: int = Field(ge=1, le=2_147_483_647, strict=True)
    status: PositionStatus = "not_started"


class PositionStatusUpdate(RequestModel):
    status: PositionStatus


class PositionResponse(TimestampedResponse):
    id: UUID
    name: str
    requirements: str
    responsibilities: str
    headcount: int
    status: PositionStatus


class CandidateUpload(RequestModel):
    name: Name
    email: Email
    position_id: UUID
    file: UploadFile


class CandidateSummary(TimestampedResponse):
    id: UUID
    name: str
    email: str
    position_id: UUID
    position_name: str
    file_name: str
    parse_status: ResumeParseStatus
    failure: JobFailure | None


class ResumeBlock(ResponseModel):
    kind: Literal["heading", "paragraph", "list_item"]
    text: str


class CandidateDetail(CandidateSummary):
    resume_text: str | None
    resume_blocks: list[ResumeBlock] | None
