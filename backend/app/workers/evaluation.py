from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Problem
from app.infrastructure.database.checkpoints import postgres_checkpointer
from app.modules.interviews.evaluation import EVALUATION_KIND, get_evaluation_rows
from app.modules.interviews.evaluation_schemas import InterviewReport
from app.modules.interviews.evaluation_workflow import compile_evaluation
from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, worker_engine


def _complete(engine, job_id: UUID, attempt: int, owner_id: UUID, *, report=None, failure=None) -> bool:
    with Session(engine) as db, db.begin():
        try:
            interview, evaluation, job = get_evaluation_rows(db, owner_id, job_id, lock=True)
        except Problem as error:
            if error.status != 404:
                raise
            return False
        if job.status != "running" or job.attempt != attempt or interview.status != "evaluating":
            return False
        now = datetime.now(timezone.utc)
        job.finished_at = interview.updated_at = now
        job.failure = failure
        if failure:
            interview.status, job.status, job.stage = "evaluation_failed", "failed", "evaluation_failed"
        else:
            evaluation.report = report.model_dump(mode="json", by_alias=True)
            interview.status, job.status, job.stage, job.progress = "completed", "succeeded", "report_ready", 100
            job.result_ref = str(evaluation.id)
    return True


def finalize_evaluation_failure(job_id: UUID, attempt: int, failure: dict) -> bool:
    engine = worker_engine()
    with Session(engine) as db:
        job = db.get(Job, job_id)
        if job is None or job.kind != EVALUATION_KIND or job.attempt != attempt or job.status != "running":
            return False
        owner_id = job.owner_id
    return _complete(engine, job_id, attempt, owner_id, failure=failure)


def process_evaluation_job(job_id: UUID, attempt: int) -> None:
    engine = worker_engine()
    with Session(engine) as db, db.begin():
        job = db.get(Job, job_id)
        if job is None or job.kind != EVALUATION_KIND or job.attempt != attempt or job.status != "running":
            return
        owner_id = job.owner_id
        try:
            interview, evaluation, job = get_evaluation_rows(db, owner_id, job_id, lock=True)
        except Problem as error:
            if error.status != 404:
                raise
            raise JobError("RELATED_RESOURCE_NOT_FOUND", "评审记录不存在或不可访问", retryable=False) from None
        questions = evaluation.frozen_input["questions"]
        if (not questions or len(questions) != interview.question_count
                or any(not question["text"].strip() for question in questions)):
            raise JobError("EVALUATION_INPUT_INVALID", "冻结的题目与回答数据不完整", retryable=False)
        if interview.status != "evaluating":
            raise JobError("EVALUATION_STATE_INVALID", "当前场次无法执行评审", retryable=False)
        job.stage, job.progress = "evaluating", 20

    def publish(report: InterviewReport):
        _complete(engine, job_id, attempt, owner_id, report=report)

    config = {
        "configurable": {"thread_id": f"interview_evaluation:{job_id}"},
        "recursion_limit": len(questions) + 8,
    }
    with postgres_checkpointer(get_settings().database_url) as checkpointer:
        graph = compile_evaluation(questions, checkpointer, publish)
        snapshot = graph.get_state(config)
        if snapshot.values.get("attempt") != attempt:
            graph.invoke({"attempt": attempt, "scores": []}, config, durability="sync")
        elif snapshot.next:
            graph.invoke(None, config, durability="sync")
