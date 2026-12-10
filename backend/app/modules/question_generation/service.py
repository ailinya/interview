from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.core.config import get_settings
from app.core.errors import Problem, resource_not_found
from app.modules.auth.models import User
from app.modules.jobs.models import Job
from app.modules.jobs.service import dispatch_job, enqueue, requeue
from app.modules.question_generation.models import GeneratedQuestion, QuestionGeneration
from app.modules.question_generation.schemas import Question, QuestionGenerationCreate, QuestionGenerationStatus
from app.modules.recruitment.service import get_generation_context
from app.modules.retrieval import service as retrieval


JOB_KIND = "question_generation"
PROMPT_VERSION = "interview-question-v1"
DIRECTED_PROMPT_VERSION = "interview-question-directed-v1"


def resolve_directed_context(db: Session, owner_id: UUID, configuration: dict):
    if "positionId" not in configuration:
        return None
    return get_generation_context(db, owner_id, UUID(configuration["positionId"]), UUID(configuration["candidateId"]))


def validate_source(db: Session, owner_id: UUID, source: dict) -> None:
    if source["type"] == "topic":
        return
    try:
        retrieval.validate_scope(db, owner_id, source)
    except Problem as problem:
        if problem.status == 404:
            raise Problem(404, "RELATED_RESOURCE_NOT_FOUND", "关联资料不存在或当前账号不可见") from None
        raise


def question_response(
    db: Session, owner_id: UUID, question_id: UUID, content: dict, created_at: datetime, updated_at: datetime,
) -> Question:
    references = content["citations"]
    if references:
        try:
            active = retrieval.current_evidence_ids(db, owner_id, content["source"], references)
        except Problem as problem:
            if problem.status != 404:
                raise
            active = set()
        references = [ref for ref in references if ref["chunkId"] in active]
    return Question.model_validate({
        **content, "id": question_id, "citations": references,
        "created_at": created_at, "updated_at": updated_at,
    })


def _status(db: Session, job: Job) -> QuestionGenerationStatus:
    questions = []
    if job.status == "succeeded":
        rows = db.scalars(select(GeneratedQuestion).where(
            GeneratedQuestion.generation_id == job.id,
        ).order_by(GeneratedQuestion.position))
        questions = [
            question_response(db, job.owner_id, row.id, row.content, job.created_at, job.updated_at)
            for row in rows
        ]
    return QuestionGenerationStatus(
        id=job.id, status=job.status, questions=questions, failure=job.failure,
        created_at=job.created_at, updated_at=job.updated_at,
    )


def _owned_job(db: Session, owner_id: UUID, generation_id: UUID, *, lock=False) -> Job:
    query = select(Job).where(Job.kind == JOB_KIND, Job.owner_id == owner_id, Job.id == generation_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    job = db.scalar(query)
    if job is None:
        raise resource_not_found()
    return job


def get_generation(db: Session, owner_id: UUID, generation_id: UUID) -> QuestionGenerationStatus:
    return _status(db, _owned_job(db, owner_id, generation_id))


def _accept(db: Session, job: Job, replay_key: tuple) -> QuestionGenerationStatus:
    result = _status(db, job)
    save_replay(db, *replay_key, result.model_dump(mode="json", by_alias=True))
    db.commit()
    dispatch_job(result.id)
    return result


def create_generation(
    db: Session, owner_id: UUID, payload: QuestionGenerationCreate, key: str,
) -> QuestionGenerationStatus:
    configuration = payload.model_dump(mode="json", by_alias=True)
    replay_key = (owner_id, "createQuestionGeneration", "", key, request_fingerprint(configuration))
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return QuestionGenerationStatus.model_validate(replay)
    validate_source(db, owner_id, configuration["source"])
    resolve_directed_context(db, owner_id, configuration)
    db.execute(select(User.id).where(User.id == owner_id).with_for_update()).scalar_one()
    recent = db.scalar(select(func.count()).select_from(Job).where(
        Job.kind == JOB_KIND, Job.owner_id == owner_id,
        Job.created_at > datetime.now(timezone.utc) - timedelta(minutes=1),
    ))
    if recent >= 15:
        raise Problem(429, "RATE_LIMITED", "新建出题任务过于频繁，请稍后重试")
    job = enqueue(db, owner_id=owner_id, kind=JOB_KIND, payload={}, stage="queued")
    db.add(QuestionGeneration(
        id=job.id, configuration=configuration, model=get_settings().qwen_chat_model,
        prompt_version=DIRECTED_PROMPT_VERSION,
    ))
    db.flush()
    return _accept(db, job, replay_key)


def retry_generation(db: Session, owner_id: UUID, generation_id: UUID, key: str) -> QuestionGenerationStatus:
    replay_key = (owner_id, "retryQuestionGeneration", str(generation_id), key, request_fingerprint({}))
    replay = find_replay(db, *replay_key)
    job = _owned_job(db, owner_id, generation_id, lock=True)
    if replay is not None:
        return QuestionGenerationStatus.model_validate(replay)
    if job.status != "failed" or not job.failure or not job.failure["retryable"]:
        raise Problem(409, "INVALID_STATE", "当前出题任务无法重试")
    generation = db.get(QuestionGeneration, job.id)
    validate_source(db, owner_id, generation.configuration["source"])
    resolve_directed_context(db, owner_id, generation.configuration)
    requeue(db, job, stage="queued")
    db.flush()
    return _accept(db, job, replay_key)
