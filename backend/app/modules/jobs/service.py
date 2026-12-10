from datetime import datetime, timedelta, timezone
from hashlib import sha256
import logging
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.infrastructure.database.session import get_engine
from app.modules.jobs.models import Job, JobDispatch

logger = logging.getLogger(__name__)
ACTIVE_STATES = ("pending", "running")
REPUBLISH_AFTER = timedelta(minutes=5)
BACKGROUND_RETRY_AFTER = timedelta(seconds=30)
BACKGROUND_ATTEMPTS = 5
BACKGROUND_RETRY_KINDS = ("document_cleanup", "interview_advance", "resume_cleanup")


class JobError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = True):
        super().__init__(code)
        self.failure = {"code": code, "message": message, "retryable": retryable}


def worker_engine():
    database_url = get_settings().database_url
    if not database_url:
        raise RuntimeError("Worker requires DATABASE_URL")
    return get_engine(database_url)


def enqueue(
    db: Session, *, owner_id: UUID, kind: str, payload: dict, stage: str,
    result_ref: str | None = None,
) -> Job:
    job = Job(owner_id=owner_id, kind=kind, payload=payload, stage=stage, result_ref=result_ref)
    db.add(job)
    db.flush()
    db.add(JobDispatch(job_id=job.id, attempt=job.attempt))
    db.flush()
    return job


def requeue(db: Session, job: Job, *, stage: str | None = None) -> None:
    job.status = "pending"
    job.attempt += 1
    job.failure = None
    job.started_at = None
    job.finished_at = None
    if stage is not None:
        job.stage = stage
        job.progress = 0
    db.add(JobDispatch(job_id=job.id, attempt=job.attempt))
    db.flush()


def dispatch_job(job_id: UUID) -> bool:
    from app.workers.celery_app import execute_job

    try:
        with Session(worker_engine()) as db, db.begin():
            delivery = db.scalar(
                select(JobDispatch).join(Job).where(
                    JobDispatch.job_id == job_id,
                    JobDispatch.attempt == Job.attempt,
                    Job.status.in_(ACTIVE_STATES),
                    _ready_for_delivery(),
                    or_(
                        JobDispatch.published_at.is_(None),
                        JobDispatch.published_at < datetime.now(timezone.utc) - REPUBLISH_AFTER,
                    ),
                ).with_for_update(of=JobDispatch, skip_locked=True)
            )
            if delivery is None:
                return False
            execute_job.apply_async(args=(str(job_id), delivery.attempt), retry=False)
            delivery.published_at = datetime.now(timezone.utc)
        return True
    except Exception as exc:
        logger.warning("Job dispatch pending job_id=%s error=%s", job_id, type(exc).__name__)
        return False


def recover_dispatches(limit: int = 100) -> int:
    with Session(worker_engine()) as db:
        job_ids = list(db.scalars(
            select(JobDispatch.job_id).join(Job).where(
                JobDispatch.attempt == Job.attempt,
                Job.status.in_(ACTIVE_STATES),
                _ready_for_delivery(),
                or_(
                    JobDispatch.published_at.is_(None),
                    JobDispatch.published_at < datetime.now(timezone.utc) - REPUBLISH_AFTER,
                ),
            ).order_by(JobDispatch.published_at.asc().nulls_first(), JobDispatch.job_id).limit(limit)
        ))
    return sum(dispatch_job(job_id) for job_id in job_ids)


def _ready_for_delivery():
    return or_(
        Job.kind.not_in(BACKGROUND_RETRY_KINDS),
        Job.attempt == 1,
        Job.updated_at < datetime.now(timezone.utc) - BACKGROUND_RETRY_AFTER,
    )


def run_job(job_id: UUID, attempt: int, handler=None) -> None:
    engine = worker_engine()
    lock_key = int.from_bytes(sha256(b"zhiyu:job:" + job_id.bytes).digest()[:8], "big", signed=True)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
        if not lock.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": lock_key}):
            return
        try:
            _run_locked(engine, job_id, attempt, handler)
        finally:
            try:
                lock.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": lock_key})
            except Exception:
                lock.invalidate()
                raise


def _run_locked(engine, job_id: UUID, attempt: int, handler) -> None:
    with Session(engine) as db, db.begin():
        job = db.get(Job, job_id, with_for_update=True)
        if job is None or job.attempt != attempt or job.status not in ACTIVE_STATES:
            return
        kind = job.kind
        job.status = "running"
        job.started_at = job.started_at or datetime.now(timezone.utc)

    failure = None
    try:
        (handler or _handler_for(kind))(job_id, attempt)
    except JobError as exc:
        failure = exc.failure
    except Exception as exc:
        logger.error("Job failed job_id=%s kind=%s error=%s", job_id, kind, type(exc).__name__)
        failure = {"code": "JOB_ERROR", "message": "后台任务执行失败", "retryable": True}

    if failure and kind == "interview_transcription":
        from app.workers.transcription import finalize_transcription_failure

        # Keep the job recoverable if the database still cannot save both terminal states.
        if finalize_transcription_failure(job_id, attempt, failure):
            return
    if failure and kind == "interview_evaluation":
        from app.workers.evaluation import finalize_evaluation_failure

        if finalize_evaluation_failure(job_id, attempt, failure):
            return

    with Session(engine) as db, db.begin():
        job = db.get(Job, job_id, with_for_update=True)
        if job is None or job.attempt != attempt or job.status != "running":
            return
        if failure and failure["retryable"] and kind in BACKGROUND_RETRY_KINDS and attempt < BACKGROUND_ATTEMPTS:
            requeue(db, job)
            logger.warning("Background job scheduled for retry job_id=%s kind=%s attempt=%s code=%s",
                           job_id, kind, job.attempt, failure["code"])
            return
        job.status = "failed" if failure else "succeeded"
        job.failure = failure
        job.finished_at = datetime.now(timezone.utc)
        if not failure:
            job.progress = 100
        logger.info("Job finished job_id=%s kind=%s attempt=%s status=%s stage=%s code=%s",
                    job_id, kind, attempt, job.status, job.stage, failure["code"] if failure else None)


def _handler_for(kind: str):
    if kind in {"document_ingest", "document_reindex", "document_cleanup"}:
        from app.workers.documents import process_document_job

        return process_document_job
    if kind == "chat_turn":
        from app.workers.knowledge_chat import process_chat_job

        return process_chat_job
    if kind == "collection":
        from app.workers.collection import process_collection_job

        return process_collection_job
    if kind == "organization":
        from app.workers.organization import process_organization_job

        return process_organization_job
    if kind == "question_generation":
        from app.workers.question_generation import process_question_generation_job

        return process_question_generation_job
    if kind == "interview_advance":
        from app.workers.interviews import process_interview_advance_job

        return process_interview_advance_job
    if kind == "interview_transcription":
        from app.workers.transcription import process_transcription_job

        return process_transcription_job
    if kind == "interview_evaluation":
        from app.workers.evaluation import process_evaluation_job

        return process_evaluation_job
    if kind == "resume_parse":
        from app.workers.resumes import process_resume_parse

        return process_resume_parse
    if kind == "resume_cleanup":
        from app.workers.resumes import process_resume_cleanup

        return process_resume_cleanup
    raise JobError("UNKNOWN_JOB_KIND", "任务类型不受支持", retryable=False)
