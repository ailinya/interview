from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Path, Query, Response

from app.api.dependencies import CurrentUser, Database
from app.api.idempotency import IdempotencyKey
from app.api.pagination import Cursor, Page, PageLimit
from app.api.v1.knowledge_bases import origin_required, prevent_private_cache
from app.modules.recruitment import service
from app.modules.recruitment.schemas import (
    CandidateDetail, CandidateSummary, CandidateUpload, PositionCreate, PositionResponse,
    PositionStatus, PositionStatusUpdate, ResumeParseStatus,
)


router = APIRouter(tags=["岗位与候选人"], dependencies=[Depends(prevent_private_cache)])
PositionId = Annotated[UUID, Path(alias="positionId")]
CandidateId = Annotated[UUID, Path(alias="candidateId")]


@router.post(
    "/positions", status_code=201, response_model=PositionResponse,
    operation_id="createInterviewPosition", dependencies=origin_required,
)
def create_position(payload: PositionCreate, db: Database, user: CurrentUser, key: IdempotencyKey):
    return service.create_position(db, user.id, payload, key)


@router.get("/positions", response_model=Page[PositionResponse], operation_id="listInterviewPositions")
def list_positions(
    db: Database, user: CurrentUser, cursor: Cursor = None, limit: PageLimit = 20,
    status: PositionStatus | None = None,
):
    return service.list_positions(db, user.id, status, limit, cursor)


@router.patch(
    "/positions/{positionId}", response_model=PositionResponse,
    operation_id="updateInterviewPositionStatus", dependencies=origin_required,
)
def update_position_status(position_id: PositionId, payload: PositionStatusUpdate, db: Database, user: CurrentUser):
    return service.update_position_status(db, user.id, position_id, payload.status)


@router.post(
    "/candidates", status_code=202, response_model=CandidateSummary,
    operation_id="uploadInterviewCandidate", dependencies=origin_required,
)
def upload_candidate(
    payload: Annotated[CandidateUpload, Form(media_type="multipart/form-data")],
    response: Response, db: Database, user: CurrentUser, key: IdempotencyKey,
):
    candidate = service.upload_candidate(
        db, user.id, payload.name, payload.email, payload.position_id, key,
        payload.file.file, payload.file.filename or "",
    )
    response.headers["Location"] = f"/api/v1/candidates/{candidate.id}"
    return candidate


@router.get("/candidates", response_model=Page[CandidateSummary], operation_id="listInterviewCandidates")
def list_candidates(
    db: Database, user: CurrentUser, cursor: Cursor = None, limit: PageLimit = 20,
    position_id: Annotated[UUID | None, Query(alias="positionId")] = None,
    parse_status: Annotated[ResumeParseStatus | None, Query(alias="parseStatus")] = None,
):
    return service.list_candidates(db, user.id, position_id, parse_status, limit, cursor)


@router.get("/candidates/{candidateId}", response_model=CandidateDetail, operation_id="getInterviewCandidate")
def get_candidate(candidate_id: CandidateId, db: Database, user: CurrentUser):
    return service.get_candidate(db, user.id, candidate_id)


@router.post(
    "/candidates/{candidateId}/retry", status_code=202, response_model=CandidateSummary,
    operation_id="retryInterviewCandidateResume", dependencies=origin_required,
)
def retry_candidate(candidate_id: CandidateId, response: Response, db: Database, user: CurrentUser, key: IdempotencyKey):
    candidate = service.retry_candidate(db, user.id, candidate_id, key)
    response.headers["Location"] = f"/api/v1/candidates/{candidate.id}"
    return candidate
