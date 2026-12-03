from datetime import datetime, timezone
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Problem
from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, worker_engine
from app.modules.knowledge_chat import service
from app.modules.knowledge_chat.models import ChatCitation, ChatRetrievalRecord, ChatSession, ChatTurn
from app.modules.knowledge_chat.schemas import ChatAnswer


def generate_answer(owner_id: UUID, **kwargs) -> dict:
    from app.ai.agents.knowledge_qa import generate_answer as answer_question

    return answer_question(owner_id, **kwargs)


def _lock_session(db: Session, job_id: UUID) -> ChatSession | None:
    return db.scalar(
        select(ChatSession).join(ChatTurn, ChatTurn.session_id == ChatSession.id)
        .join(Job, Job.id == ChatTurn.job_id)
        .where(ChatTurn.job_id == job_id, ChatSession.owner_id == Job.owner_id)
        .with_for_update(of=ChatSession)
    )


def process_chat_job(job_id: UUID, attempt: int) -> None:
    engine = worker_engine()
    with Session(engine) as db, db.begin():
        session = _lock_session(db, job_id)
        if session is None:
            return
        job = db.get(Job, job_id)
        if job.attempt != attempt or job.status != "running":
            return
        owner_id, session_id = session.owner_id, session.id
        turn = db.scalar(select(ChatTurn).where(ChatTurn.job_id == job_id))
        scope, question, allow_web = turn.scope, turn.question, turn.allow_web
        try:
            service.check_scope(db, owner_id, scope)
        except Problem as exc:
            if exc.status == 404:
                raise JobError("RELATED_RESOURCE_NOT_FOUND", "关联资料已删除或不可访问", retryable=False) from None
            raise
        history = service.model_history(db, session, scope, allow_web)

    result = generate_answer(
        owner_id, question=question, scope=scope, allow_web=allow_web, history=history,
    )
    try:
        answer = ChatAnswer.model_validate(result)
    except ValidationError:
        raise JobError("INVALID_MODEL_OUTPUT", "模型返回的回答或引用格式无效") from None
    citations = [citation.model_dump(mode="json", by_alias=True) for citation in answer.citations]
    records = result.get("retrievalRecords") or [{
        "source": "answer",
        "evidenceStatus": answer.evidence_status,
        "citationIds": [citation["id"] for citation in citations],
    }]
    references = [
        ref for record in records if record.get("source") == "answer_provenance"
        for ref in record["documents"]
    ]

    with Session(engine) as db, db.begin():
        session = _lock_session(db, job_id)
        if session is None:
            return
        job = db.get(Job, job_id, with_for_update=True)
        if job.attempt != attempt or job.status != "running":
            return
        if references:
            from app.modules.retrieval.service import current_evidence_ids

            try:
                active = current_evidence_ids(db, owner_id, scope, references, lock=True)
            except Problem:
                raise JobError("RELATED_RESOURCE_NOT_FOUND", "关联资料已删除或不可访问",
                               retryable=False) from None
            if len(active) != len({ref["chunkId"] for ref in references}):
                raise JobError("EVIDENCE_CHANGED", "回答期间资料发生变更，请重试")
        turn = db.scalar(select(ChatTurn).where(ChatTurn.job_id == job_id))
        turn.answer_message_id = answer.message_id
        turn.answer_content = answer.content
        turn.evidence_status = answer.evidence_status
        db.add_all(
            ChatCitation(turn_id=turn.id, position=i, payload=citation)
            for i, citation in enumerate(citations)
        )
        db.add_all(
            ChatRetrievalRecord(turn_id=turn.id, attempt=attempt, position=i, payload=record)
            for i, record in enumerate(records)
        )
        finished_at = datetime.now(timezone.utc)
        session.history_revision += 1
        session.updated_at = finished_at
        job.status = "succeeded"
        job.stage = "answer_saved"
        job.progress = 100
        job.finished_at = finished_at
        job.result_ref = str(turn.id)

    with Session(engine) as db, db.begin():
        session = db.get(ChatSession, session_id, with_for_update=True)
        if session is not None:
            service.refresh_history(db, session)
