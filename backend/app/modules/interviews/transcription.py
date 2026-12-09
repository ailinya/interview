from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.api.schemas import RequestModel, ResponseModel, without_nul
from app.core.errors import Problem, resource_not_found
from app.modules.documents.schemas import JobFailure, JobStatus
from app.modules.interviews.models import Interview, InterviewAnswer
from app.modules.interviews.schemas import InterviewAnswer as AnswerResponse
from app.modules.jobs.models import Job
from app.modules.jobs.service import dispatch_job, enqueue, requeue


TRANSCRIPTION_KIND = "interview_transcription"
FROZEN_STATES = {"evaluating", "completed", "evaluation_failed"}


class TranscriptCorrection(RequestModel):
    text: Annotated[str, Field(min_length=1, max_length=30000, pattern=r"\S"), AfterValidator(without_nul)]


class TranscriptionJob(ResponseModel):
    id: UUID
    answer_id: UUID
    status: JobStatus
    attempt: int = Field(ge=1)
    failure: JobFailure | None
    updated_at: datetime

    @field_validator("updated_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        return value.astimezone(timezone.utc)


def record_attempt(job: Job, status: str, when: datetime, failure: dict | None = None) -> None:
    key = str(job.attempt)
    attempts = job.payload.get("attempts", {})
    history = {**attempts.get(key, {}), "status": status, "updatedAt": when.isoformat(), "failure": failure}
    job.payload = {**job.payload, "attempts": {**attempts, key: history}}


def enqueue_transcription(db: Session, answer: InterviewAnswer) -> UUID:
    interview = db.get(Interview, answer.interview_id)
    job = enqueue(db, owner_id=interview.owner_id, kind=TRANSCRIPTION_KIND, stage="queued", payload={
        "answerId": str(answer.id), "audioId": str(answer.audio_id),
    })
    record_attempt(job, "pending", datetime.now(timezone.utc))
    answer.transcription_job_id = job.id
    answer.status = "transcription_pending"
    return job.id


def enqueue_transcript_advance(db: Session, interview: Interview) -> UUID:
    from app.modules.interviews.service import _enqueue_advance

    return _enqueue_advance(db, interview)


def _get_answer(db: Session, owner_id: UUID, answer_id: UUID, *, lock: bool = False):
    query = (select(Interview, InterviewAnswer).join(InterviewAnswer, InterviewAnswer.interview_id == Interview.id)
             .where(Interview.owner_id == owner_id, InterviewAnswer.id == answer_id))
    if lock:
        query = query.with_for_update(of=Interview).execution_options(populate_existing=True)
    row = db.execute(query).one_or_none()
    if row is None:
        raise resource_not_found()
    return row


def _get_job(db: Session, interview: Interview, answer: InterviewAnswer, *, lock: bool = False) -> Job:
    query = select(Job).where(
        Job.id == answer.transcription_job_id, Job.owner_id == interview.owner_id, Job.kind == TRANSCRIPTION_KIND,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    job = db.scalar(query)
    if job is None:
        raise resource_not_found()
    return job


def _status(job: Job, answer_id: UUID) -> TranscriptionJob:
    return TranscriptionJob(
        id=job.id, answer_id=answer_id, status=job.status, attempt=job.attempt,
        failure=job.failure, updated_at=job.updated_at,
    )


def _require_unfrozen(interview: Interview) -> None:
    if interview.status in FROZEN_STATES:
        raise Problem(409, "EVALUATION_INPUT_LOCKED", "评审输入已冻结")


def get_transcription(db: Session, owner_id: UUID, answer_id: UUID) -> TranscriptionJob:
    interview, answer = _get_answer(db, owner_id, answer_id)
    return _status(_get_job(db, interview, answer), answer.id)


def retry_transcription(db: Session, owner_id: UUID, answer_id: UUID, key: str) -> TranscriptionJob:
    replay_key = (owner_id, "retryAnswerTranscription", str(answer_id), key, request_fingerprint({}))
    replay = find_replay(db, *replay_key)
    interview, answer = _get_answer(db, owner_id, answer_id, lock=True)
    if replay is not None:
        return TranscriptionJob.model_validate(replay)
    _require_unfrozen(interview)
    job = _get_job(db, interview, answer, lock=True)
    if (answer.status != "transcription_failed" or job.status != "failed"
            or not (job.failure or {}).get("retryable") or answer.text_source == "corrected"):
        raise Problem(409, "INVALID_STATE", "当前转写任务无法重试")
    requeue(db, job, stage="queued")
    now = datetime.now(timezone.utc)
    record_attempt(job, "pending", now)
    answer.status = "transcription_pending"
    answer.failure = None
    answer.updated_at = interview.updated_at = now
    db.flush()
    result = _status(job, answer.id)
    save_replay(db, *replay_key, result.model_dump(mode="json", by_alias=True))
    db.commit()
    dispatch_job(job.id)
    return result


def correct_transcript(db: Session, owner_id: UUID, answer_id: UUID, text: str) -> AnswerResponse:
    from app.modules.interviews.service import prepare_evaluation

    interview, answer = _get_answer(db, owner_id, answer_id, lock=True)
    _require_unfrozen(interview)
    if answer.mode != "audio":
        raise Problem(409, "INVALID_STATE", "仅录音回答支持修正转写文本")
    if answer.text_source == "corrected" and answer.text == text:
        return AnswerResponse.model_validate(answer)
    now = datetime.now(timezone.utc)
    if answer.transcription_job_id is not None:
        job = _get_job(db, interview, answer, lock=True)
        if job.status in {"pending", "running"}:
            job.status = "cancelled"
            job.finished_at = now
            record_attempt(job, "cancelled", now)
    answer.text = text
    answer.text_source = "corrected"
    answer.status = "ready"
    answer.failure = None
    answer.updated_at = interview.updated_at = now
    evaluation_id = prepare_evaluation(db, interview)
    event_id = enqueue_transcript_advance(db, interview)
    result = AnswerResponse.model_validate(answer)
    db.commit()
    dispatch_job(event_id)
    if evaluation_id is not None:
        dispatch_job(evaluation_id)
    return result
