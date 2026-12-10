from dataclasses import dataclass
import logging
from pathlib import PurePosixPath
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.api.pagination import paginate
from app.core.config import get_settings
from app.core.errors import Problem, database_unavailable, resource_not_found
from app.infrastructure.storage import rustfs
from app.modules.documents.uploads import validate_upload
from app.modules.jobs.models import Job
from app.modules.jobs.service import dispatch_job, enqueue, requeue
from app.modules.recruitment.models import Candidate, Position
from app.modules.recruitment.schemas import (
    CandidateDetail, CandidateSummary, PositionCreate, PositionResponse, PositionStatus, ResumeParseStatus,
)


logger = logging.getLogger(__name__)
RESUME_PARSE_KIND = "resume_parse"
RESUME_CLEANUP_KIND = "resume_cleanup"
PARSE_STATUS = {
    "pending": "queued", "running": "running", "succeeded": "succeeded", "failed": "failed", "cancelled": "failed",
}


def _owned_position(db: Session, owner_id: UUID, position_id: UUID) -> Position:
    position = db.scalar(select(Position).where(Position.id == position_id, Position.owner_id == owner_id))
    if position is None:
        raise resource_not_found()
    return position


def _owned_candidate(db: Session, owner_id: UUID, candidate_id: UUID) -> Candidate:
    candidate = db.scalar(select(Candidate).where(Candidate.id == candidate_id, Candidate.owner_id == owner_id))
    if candidate is None:
        raise resource_not_found()
    return candidate


def _candidate_job(db: Session, candidate: Candidate, *, lock: bool = False) -> Job:
    statement = select(Job).where(
        Job.id == candidate.parse_job_id, Job.owner_id == candidate.owner_id, Job.kind == RESUME_PARSE_KIND,
    )
    if lock:
        statement = statement.with_for_update()
    job = db.scalar(statement)
    if job is None:
        raise resource_not_found()
    return job


def _candidate_summary(candidate: Candidate, position_name: str, job: Job) -> CandidateSummary:
    return CandidateSummary(
        id=candidate.id,
        name=candidate.name,
        email=candidate.email,
        position_id=candidate.position_id,
        position_name=position_name,
        file_name=candidate.file_name,
        parse_status=PARSE_STATUS[job.status],
        failure=job.failure,
        created_at=candidate.created_at,
        updated_at=max(candidate.updated_at, job.updated_at),
    )


def create_position(db: Session, owner_id: UUID, payload: PositionCreate, key: str) -> PositionResponse:
    fields = payload.model_dump()
    replay_key = (owner_id, "createInterviewPosition", "", key, request_fingerprint(fields))
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return PositionResponse.model_validate(replay)
    position = Position(owner_id=owner_id, **fields)
    db.add(position)
    db.flush()
    result = PositionResponse.model_validate(position)
    save_replay(db, *replay_key, result.model_dump(mode="json"))
    db.commit()
    return result


def list_positions(db: Session, owner_id: UUID, status: PositionStatus | None, limit: int, cursor: str | None):
    statement = select(Position).where(Position.owner_id == owner_id)
    if status is not None:
        statement = statement.where(Position.status == status)
    return paginate(
        db, statement, Position, Position.created_at,
        limit=limit, cursor=cursor, scope=("interview-positions", owner_id, status), descending=True,
    )


def update_position_status(db: Session, owner_id: UUID, position_id: UUID, status: PositionStatus) -> PositionResponse:
    position = _owned_position(db, owner_id, position_id)
    position.status = status
    db.flush()
    result = PositionResponse.model_validate(position)
    db.commit()
    return result


def _compensate_upload(db: Session, owner_id: UUID, candidate_id: UUID, object_key: str) -> None:
    try:
        # A lost commit acknowledgement may have left a valid candidate referencing the file.
        if db.get(Candidate, candidate_id) is not None:
            return
        try:
            rustfs.remove_object(object_key)
        except rustfs.StorageUnavailable:
            job_id = enqueue(
                db, owner_id=owner_id, kind=RESUME_CLEANUP_KIND,
                payload={"object_key": object_key}, stage="queued",
            ).id
            db.commit()
            dispatch_job(job_id)
    except Exception:
        db.rollback()
        logger.warning("resume_upload_cleanup_failed candidate_id=%s", candidate_id)


def upload_candidate(
    db: Session, owner_id: UUID, name: str, email: str, position_id: UUID,
    key: str, stream: BinaryIO, filename: str,
) -> CandidateSummary:
    position = _owned_position(db, owner_id, position_id)
    if PurePosixPath(filename).suffix.lower() not in {".pdf", ".docx"}:
        raise Problem(415, "UNSUPPORTED_FILE_TYPE", "简历只支持 PDF 或 DOCX")
    metadata = validate_upload(stream, filename, max_bytes=get_settings().document_max_bytes)
    fingerprint = request_fingerprint({
        "name": name, "email": email, "positionId": str(position_id), "fileName": metadata.name, "sha256": metadata.digest,
    })
    replay_key = (owner_id, "uploadInterviewCandidate", "", key, fingerprint)
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return CandidateSummary.model_validate(replay)

    candidate_id = uuid4()
    object_key = f"interview-resumes/{owner_id}/{candidate_id}"
    try:
        rustfs.store_object(object_key, stream, metadata.size, metadata.media_type)
        job = enqueue(
            db, owner_id=owner_id, kind=RESUME_PARSE_KIND, payload={"candidate_id": str(candidate_id)}, stage="queued",
        )
        candidate = Candidate(
            id=candidate_id, owner_id=owner_id, position_id=position_id, parse_job_id=job.id,
            name=name, email=email, file_name=metadata.name, file_size=metadata.size,
            media_type=metadata.media_type, object_key=object_key,
        )
        db.add(candidate)
        db.flush()
        result = _candidate_summary(candidate, position.name, job)
        save_replay(db, *replay_key, result.model_dump(mode="json"))
        job_id = job.id
        db.commit()
    except Exception as error:
        db.rollback()
        _compensate_upload(db, owner_id, candidate_id, object_key)
        if isinstance(error, rustfs.StorageUnavailable):
            raise database_unavailable() from None
        raise
    dispatch_job(job_id)
    return result


def list_candidates(
    db: Session, owner_id: UUID, position_id: UUID | None, parse_status: ResumeParseStatus | None,
    limit: int, cursor: str | None,
):
    statement = select(Candidate).join(Job, Job.id == Candidate.parse_job_id).where(
        Candidate.owner_id == owner_id, Job.owner_id == owner_id, Job.kind == RESUME_PARSE_KIND
    )
    if position_id is not None:
        _owned_position(db, owner_id, position_id)
        statement = statement.where(Candidate.position_id == position_id)
    if parse_status is not None:
        statement = statement.where(Job.status.in_([key for key, value in PARSE_STATUS.items() if value == parse_status]))
    page = paginate(
        db, statement, Candidate, Candidate.created_at, limit=limit, cursor=cursor,
        scope=("interview-candidates", owner_id, position_id, parse_status), descending=True,
    )
    candidates = page["items"]
    if not candidates:
        return page
    position_names = dict(db.execute(
        select(Position.id, Position.name).where(
            Position.owner_id == owner_id, Position.id.in_({item.position_id for item in candidates}),
        )
    ).all())
    jobs = {job.id: job for job in db.scalars(select(Job).where(
        Job.owner_id == owner_id, Job.id.in_({item.parse_job_id for item in candidates}),
    ))}
    page["items"] = [
        _candidate_summary(candidate, position_names[candidate.position_id], jobs[candidate.parse_job_id])
        for candidate in candidates
    ]
    return page


def get_candidate(db: Session, owner_id: UUID, candidate_id: UUID) -> CandidateDetail:
    candidate = _owned_candidate(db, owner_id, candidate_id)
    position = _owned_position(db, owner_id, candidate.position_id)
    job = _candidate_job(db, candidate)
    summary = _candidate_summary(candidate, position.name, job)
    succeeded = job.status == "succeeded"
    return CandidateDetail(
        **summary.model_dump(),
        resume_text=candidate.resume_text if succeeded else None,
        resume_blocks=candidate.resume_blocks if succeeded else None,
    )


def retry_candidate(db: Session, owner_id: UUID, candidate_id: UUID, key: str) -> CandidateSummary:
    candidate = _owned_candidate(db, owner_id, candidate_id)
    replay_key = (owner_id, "retryInterviewCandidateResume", str(candidate_id), key, request_fingerprint({}))
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return CandidateSummary.model_validate(replay)
    job = _candidate_job(db, candidate, lock=True)
    if job.status != "failed" or not job.failure or not job.failure["retryable"]:
        raise Problem(409, "INVALID_STATE", "当前简历解析任务无法重试")
    position = _owned_position(db, owner_id, candidate.position_id)
    requeue(db, job, stage="queued")
    result = _candidate_summary(candidate, position.name, job)
    save_replay(db, *replay_key, result.model_dump(mode="json"))
    job_id = job.id
    db.commit()
    dispatch_job(job_id)
    return result


@dataclass(frozen=True)
class GenerationContext:
    position_name: str
    requirements: str
    responsibilities: str
    resume_text: str


def get_generation_context(db: Session, owner_id: UUID, position_id: UUID, candidate_id: UUID) -> GenerationContext:
    position = _owned_position(db, owner_id, position_id)
    candidate = _owned_candidate(db, owner_id, candidate_id)
    if candidate.position_id != position.id:
        raise Problem(409, "CANDIDATE_POSITION_MISMATCH", "候选人不属于所选岗位")
    if _candidate_job(db, candidate).status != "succeeded" or not candidate.resume_text:
        raise Problem(409, "RESUME_NOT_READY", "候选人简历尚未解析成功")
    return GenerationContext(position.name, position.requirements, position.responsibilities, candidate.resume_text)
