from hashlib import sha256
from uuid import UUID

from psycopg import OperationalError as PostgresUnavailable
from sqlalchemy import select
from sqlalchemy.exc import DisconnectionError, OperationalError, TimeoutError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.infrastructure.database.checkpoints import postgres_checkpointer
from app.modules.interviews.workflow import advance_interview, compile_interview
from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, worker_engine


def process_interview_advance_job(job_id: UUID, attempt: int) -> None:
    try:
        _process_interview_advance(job_id, attempt)
    except (DisconnectionError, OperationalError, PostgresUnavailable, TimeoutError):
        raise JobError("INTERVIEW_ADVANCE_UNAVAILABLE", "面试进度同步暂不可用") from None


def _process_interview_advance(job_id: UUID, attempt: int) -> None:
    from app.modules.interviews.models import INTERVIEW_ADVANCE_KIND, Interview, InterviewAnswer, InterviewQuestionSnapshot

    engine = worker_engine()
    with Session(engine) as db:
        job = db.get(Job, job_id)
        if job is None or job.kind != INTERVIEW_ADVANCE_KIND or job.status != "running" or job.attempt != attempt:
            return
        owner_id = job.owner_id
        try:
            interview_id = UUID(job.payload["interviewId"])
        except (KeyError, TypeError, ValueError, AttributeError):
            raise JobError("INTERVIEW_EVENT_INVALID", "面试推进事件缺少有效场次", retryable=False) from None

    lock_key = int.from_bytes(sha256(b"zhiyu:interview:" + interview_id.bytes).digest()[:8], "big", signed=True)
    # Use the checkpointer's dedicated PostgreSQL connection for the per-interview lock.
    with postgres_checkpointer(get_settings().database_url) as checkpointer:
        checkpointer.conn.execute("SELECT pg_advisory_lock(%s)", (lock_key,))
        try:
            with Session(engine) as db:
                interview = db.scalar(select(Interview).where(
                    Interview.id == interview_id, Interview.owner_id == owner_id,
                ))
                if interview is None:
                    raise JobError("RELATED_RESOURCE_NOT_FOUND", "面试场次不存在或不可访问", retryable=False)
                config = {"configurable": {"thread_id": interview.thread_id}}
                question_ids = [str(value) for value in db.scalars(select(
                    InterviewQuestionSnapshot.id,
                ).where(
                    InterviewQuestionSnapshot.interview_id == interview.id,
                ).order_by(InterviewQuestionSnapshot.position))]
                if not question_ids or len(question_ids) != interview.question_count:
                    raise JobError("INTERVIEW_CHECKPOINT_INVALID", "面试题目快照不完整", retryable=False)
                submissions = db.execute(select(
                    InterviewAnswer.interview_question_id,
                    InterviewAnswer.id,
                    InterviewAnswer.status,
                    InterviewAnswer.text.is_not(None),
                ).where(InterviewAnswer.interview_id == interview.id)).all()
                answers = {str(question_id): str(answer_id) for question_id, answer_id, _, _ in submissions}
                finish_ready = (
                    interview.finish_requested_at is not None
                    and interview.status in {"evaluating", "completed", "evaluation_failed"}
                    and len(answers) == interview.question_count
                    and all(status == "ready" and has_text for _, _, status, has_text in submissions)
                )
            graph = compile_interview(checkpointer)
            advance_interview(graph, config, question_ids, answers, finish_ready=finish_ready)
        finally:
            if not checkpointer.conn.closed:
                checkpointer.conn.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
