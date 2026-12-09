from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.core.errors import Problem, resource_not_found
from app.modules.interviews.evaluation_schemas import EvaluationStatus
from app.modules.interviews.models import EVALUATION_KIND, Interview, InterviewEvaluation
from app.modules.jobs.models import Job
from app.modules.jobs.service import dispatch_job, requeue
from app.modules.retrieval import service as retrieval


def get_evaluation_rows(db: Session, owner_id: UUID, evaluation_id: UUID, *, lock: bool = False):
    statement = (
        select(Interview, InterviewEvaluation, Job)
        .join(InterviewEvaluation, InterviewEvaluation.interview_id == Interview.id)
        .join(Job, Job.id == InterviewEvaluation.id)
        .where(Interview.owner_id == owner_id, InterviewEvaluation.id == evaluation_id,
               Job.kind == EVALUATION_KIND, Job.owner_id == owner_id)
    )
    if lock:
        statement = statement.with_for_update(of=(Interview, Job)).execution_options(populate_existing=True)
    rows = db.execute(statement).one_or_none()
    if rows is None:
        raise resource_not_found()
    return rows


def _visible_report(db: Session, interview: Interview, evaluation, job: Job) -> dict | None:
    if job.status != "succeeded" or evaluation.report is None:
        return None
    sources = {item["interviewQuestionId"]: item.get("source") for item in evaluation.frozen_input["questions"]}
    answers = []
    for answer in evaluation.report["answers"]:
        source = sources.get(answer["interviewQuestionId"])
        citations = answer["citations"]
        if citations and source and source.get("type") != "topic":
            try:
                active = retrieval.current_evidence_ids(db, interview.owner_id, source, citations)
            except Problem as problem:
                if problem.status != 404:
                    raise
                active = set()
            citations = [citation for citation in citations if citation["chunkId"] in active]
        else:
            citations = []
        answers.append({**answer, "citations": citations})
    return {**evaluation.report, "answers": answers}


def _status(db: Session, interview: Interview, evaluation, job: Job) -> EvaluationStatus:
    return EvaluationStatus(
        id=evaluation.id, interview_id=interview.id, status=job.status,
        report=_visible_report(db, interview, evaluation, job),
        failure=job.failure, updated_at=job.updated_at,
    )


def get_evaluation(db: Session, owner_id: UUID, evaluation_id: UUID) -> EvaluationStatus:
    return _status(db, *get_evaluation_rows(db, owner_id, evaluation_id))


def retry_evaluation(db: Session, owner_id: UUID, evaluation_id: UUID, key: str) -> EvaluationStatus:
    replay_key = (owner_id, "retryEvaluation", str(evaluation_id), key, request_fingerprint({}))
    replay = find_replay(db, *replay_key)
    interview, evaluation, job = get_evaluation_rows(db, owner_id, evaluation_id, lock=True)
    if replay is not None:
        return EvaluationStatus.model_validate(replay)
    if (interview.status != "evaluation_failed" or job.status != "failed"
            or evaluation.report is not None or not (job.failure or {}).get("retryable")):
        raise Problem(409, "INVALID_STATE", "当前评审任务无法重试")
    requeue(db, job, stage="queued")
    interview.status = "evaluating"
    interview.updated_at = datetime.now(timezone.utc)
    db.flush()
    result = _status(db, interview, evaluation, job)
    save_replay(db, *replay_key, result.model_dump(mode="json", by_alias=True))
    db.commit()
    dispatch_job(evaluation_id)
    return result
