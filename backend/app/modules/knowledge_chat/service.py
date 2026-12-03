from datetime import datetime, timezone
import json
from uuid import UUID, uuid4

from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import and_, delete, or_, select
from sqlalchemy.orm import Session

from app.api.idempotency import RequestIdempotency, find_replay, request_fingerprint, save_replay
from app.api.pagination import paginate
from app.core.config import get_settings
from app.core.errors import Problem, resource_not_found
from app.modules.documents.models import Document
from app.modules.jobs.models import Job
from app.modules.jobs.service import ACTIVE_STATES, dispatch_job, enqueue, requeue
from app.modules.knowledge_base.models import KnowledgeBase
from app.modules.knowledge_chat.models import ChatSession, ChatTurn
from app.modules.knowledge_chat.schemas import ChatTurnCreate, ChatTurnResponse


def list_sessions(db: Session, owner_id: UUID, *, limit: int, cursor: str | None):
    return paginate(
        db, select(ChatSession).where(ChatSession.owner_id == owner_id),
        ChatSession, ChatSession.created_at,
        limit=limit, cursor=cursor, scope=("chat-sessions", owner_id), descending=True,
    )


def create_session(db: Session, owner_id: UUID, title: str) -> ChatSession:
    session = ChatSession(owner_id=owner_id, title=title)
    db.add(session)
    db.commit()
    return session


def get_session(
    db: Session, owner_id: UUID, session_id: UUID, *, lock: bool = False,
) -> ChatSession:
    statement = select(ChatSession).where(
        ChatSession.id == session_id, ChatSession.owner_id == owner_id,
    )
    if lock:
        statement = statement.with_for_update()
    session = db.scalar(statement)
    if session is None:
        raise resource_not_found()
    return session


def delete_session(db: Session, owner_id: UUID, session_id: UUID) -> None:
    session = get_session(db, owner_id, session_id, lock=True)
    job_ids = list(db.scalars(select(ChatTurn.job_id).where(ChatTurn.session_id == session_id)))
    db.delete(session)
    db.flush()
    if job_ids:
        db.execute(delete(Job).where(Job.owner_id == owner_id, Job.id.in_(job_ids)))
    db.execute(delete(RequestIdempotency).where(
        RequestIdempotency.owner_id == owner_id,
        or_(
            and_(
                RequestIdempotency.operation == "submitChatTurn",
                RequestIdempotency.resource == str(session_id),
            ),
            and_(
                RequestIdempotency.operation == "retryChatTurn",
                RequestIdempotency.resource.startswith(f"{session_id}/"),
            ),
        ),
    ))
    db.commit()
    _cache_delete(owner_id, session_id)


def _get_turn(db: Session, session_id: UUID, turn_id: UUID) -> ChatTurn:
    turn = db.scalar(
        select(ChatTurn).where(ChatTurn.id == turn_id, ChatTurn.session_id == session_id)
    )
    if turn is None:
        raise resource_not_found()
    return turn


def _latest_turn(db: Session, session_id: UUID) -> ChatTurn | None:
    return db.scalar(
        select(ChatTurn).where(ChatTurn.session_id == session_id)
        .order_by(ChatTurn.sequence.desc()).limit(1)
    )


def _answer(turn: ChatTurn) -> dict | None:
    if turn.answer_message_id is None:
        return None
    references = [
        ref
        for record in turn.retrieval_records
        if record.attempt == turn.job.attempt and record.payload.get("source") == "answer_provenance"
        for ref in record.payload["documents"]
    ]
    return {
        "messageId": str(turn.answer_message_id),
        "content": turn.answer_content,
        "evidenceStatus": turn.evidence_status,
        "citations": [citation.payload for citation in turn.citations],
        "_documentIds": [ref["documentId"] for ref in references],
        "_documentRefs": references,
    }


def _visible_answers(db: Session, owner_id: UUID, answers: list[dict | None]) -> list[dict | None]:
    document_ids = {
        UUID(citation["documentId"])
        for answer in answers if answer is not None
        for citation in answer["citations"] if "documentId" in citation
    }
    document_ids.update(
        UUID(document_id)
        for answer in answers if answer is not None for document_id in answer.get("_documentIds", [])
    )
    if not document_ids:
        return answers
    visible = set(db.scalars(
        select(Document.id)
        .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
        .where(Document.id.in_(document_ids), KnowledgeBase.owner_id == owner_id)
    ))
    result = []
    for answer in answers:
        if answer is None:
            result.append(None)
            continue
        citations = [
            citation for citation in answer["citations"]
            if "documentId" not in citation or UUID(citation["documentId"]) in visible
        ]
        if len(citations) < len(answer["citations"]) or any(
            UUID(document_id) not in visible for document_id in answer.get("_documentIds", [])
        ):
            # Generated text can paraphrase a revoked excerpt anywhere in the answer.
            answer = {
                **answer,
                "content": "部分引用资料已删除或不可访问，原回答已隐藏。",
                "evidenceStatus": "insufficient",
                "citations": citations,
            }
        result.append(answer)
    return result


def _turn_response(turn: ChatTurn, answer: dict | None) -> ChatTurnResponse:
    return ChatTurnResponse(
        id=turn.id,
        session_id=turn.session_id,
        question_message_id=turn.question_message_id,
        question=turn.question,
        scope=turn.scope,
        allow_web=turn.allow_web,
        status=turn.job.status,
        answer=answer,
        failure=turn.job.failure,
        created_at=turn.created_at,
        finished_at=turn.job.finished_at,
    )


def get_turn(db: Session, owner_id: UUID, session_id: UUID, turn_id: UUID) -> ChatTurnResponse:
    get_session(db, owner_id, session_id)
    turn = _get_turn(db, session_id, turn_id)
    answer, = _visible_answers(db, owner_id, [_answer(turn)])
    return _turn_response(turn, answer)


def list_turns(
    db: Session, owner_id: UUID, session_id: UUID, *, limit: int, cursor: str | None,
):
    get_session(db, owner_id, session_id)
    page = paginate(
        db, select(ChatTurn).where(ChatTurn.session_id == session_id),
        ChatTurn, ChatTurn.sequence,
        limit=limit, cursor=cursor, scope=("chat-turns", owner_id, session_id),
    )
    turns = page["items"]
    answers = _visible_answers(db, owner_id, [_answer(turn) for turn in turns])
    page["items"] = [_turn_response(turn, answer) for turn, answer in zip(turns, answers, strict=True)]
    return page


def check_scope(db: Session, owner_id: UUID, scope: dict) -> None:
    from app.modules.retrieval.service import validate_scope

    try:
        validate_scope(db, owner_id, scope)
    except Problem as problem:
        if problem.status == 404:
            raise Problem(404, "RELATED_RESOURCE_NOT_FOUND", "关联资料不存在或当前账号不可见") from None
        raise


def submit_turn(
    db: Session, owner_id: UUID, session_id: UUID, question: ChatTurnCreate, key: str,
) -> dict:
    session = get_session(db, owner_id, session_id, lock=True)
    request = question.model_dump(mode="json", by_alias=True)
    replay_key = (owner_id, "submitChatTurn", str(session_id), key, request_fingerprint(request))
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return replay
    check_scope(db, owner_id, request["scope"])
    latest = _latest_turn(db, session_id)
    if latest is not None and latest.job.status in ACTIVE_STATES:
        raise Problem(409, "CHAT_TURN_RUNNING", "此会话已有正在处理的问题")
    turn_id = uuid4()
    job = enqueue(db, owner_id=owner_id, kind="chat_turn", payload={"turnId": str(turn_id)}, stage="queued")
    turn = ChatTurn(
        id=turn_id,
        session_id=session_id,
        job=job,
        sequence=latest.sequence + 1 if latest else 1,
        question=question.question,
        scope=request["scope"],
        allow_web=question.allow_web,
    )
    db.add(turn)
    session.updated_at = datetime.now(timezone.utc)
    db.flush()
    return _accept(db, turn, replay_key)


def retry_turn(db: Session, owner_id: UUID, session_id: UUID, turn_id: UUID, key: str) -> dict:
    session = get_session(db, owner_id, session_id, lock=True)
    turn = _get_turn(db, session_id, turn_id)
    replay_key = (
        owner_id, "retryChatTurn", f"{session_id}/{turn_id}", key, request_fingerprint({}),
    )
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return replay
    latest = _latest_turn(db, session_id)
    if latest is not None and latest.job.status in ACTIVE_STATES:
        raise Problem(409, "CHAT_TURN_RUNNING", "此会话已有正在处理的问题")
    job = db.get(Job, turn.job_id, populate_existing=True, with_for_update=True)
    if latest is not turn or job.status != "failed" or not (job.failure or {}).get("retryable"):
        raise Problem(409, "INVALID_STATE", "只能重试本会话最后一轮可重试的失败")
    check_scope(db, owner_id, turn.scope)
    requeue(db, job, stage="queued")
    session.updated_at = datetime.now(timezone.utc)
    return _accept(db, turn, replay_key)


def _accept(db: Session, turn: ChatTurn, replay_key: tuple) -> dict:
    result = _turn_response(turn, None).model_dump(mode="json", by_alias=True)
    job_id = turn.job_id
    save_replay(db, *replay_key, result)
    db.commit()
    dispatch_job(job_id)
    return result


def _cache_key(owner_id: UUID, session_id: UUID) -> str:
    return f"zhiyu:chat:history:{owner_id}:{session_id}"


def _redis() -> Redis | None:
    url = get_settings().redis_url
    if url is None:
        return None
    return Redis.from_url(url, socket_connect_timeout=0.4, socket_timeout=0.4)


def _cache_delete(owner_id: UUID, session_id: UUID) -> None:
    try:
        if (redis := _redis()) is not None:
            with redis:
                redis.delete(_cache_key(owner_id, session_id))
    except RedisError:
        return


def _read_recent_turns(db: Session, session_id: UUID) -> list[dict]:
    turns = list(db.scalars(
        select(ChatTurn).where(
            ChatTurn.session_id == session_id, ChatTurn.answer_message_id.is_not(None),
        ).order_by(ChatTurn.sequence.desc()).limit(6)
    ))
    return [
        {
            "question": turn.question, "answer": _answer(turn), "scope": turn.scope, "allowWeb": turn.allow_web,
            "publicQueries": [
                record.payload["publicQuery"]
                for record in turn.retrieval_records
                if record.attempt == turn.job.attempt and record.payload.get("source") == "web"
                and isinstance(record.payload.get("publicQuery"), str)
            ],
        }
        for turn in reversed(turns)
    ]


def _recent_turns(db: Session, session: ChatSession, *, refresh: bool = False) -> list[dict]:
    try:
        if (redis := _redis()) is not None:
            with redis:
                key = _cache_key(session.owner_id, session.id)
                if not refresh and (value := redis.get(key)) is not None:
                    cached = json.loads(value)
                    if cached.get("schemaVersion") == 3 and cached["revision"] == session.history_revision:
                        return cached["turns"]
                turns = _read_recent_turns(db, session.id)
                redis.setex(key, 1800, json.dumps({
                    "schemaVersion": 3, "revision": session.history_revision, "turns": turns,
                }))
                return turns
    except (RedisError, ValueError, TypeError, KeyError):
        pass
    return _read_recent_turns(db, session.id)


def model_history(db: Session, session: ChatSession, scope: dict, allow_web: bool) -> list[dict]:
    from app.modules.retrieval.service import current_evidence_ids

    turns = _recent_turns(db, session)
    answers = _visible_answers(db, session.owner_id, [turn["answer"] for turn in turns])
    history = []
    for turn, answer in zip(turns, answers, strict=True):
        history.append({"role": "user", "content": turn["question"]})
        same_scope = turn.get("scope") == scope and (allow_web or turn.get("allowWeb") is False)
        if same_scope:
            references = answer.get("_documentRefs") or [
                item for item in answer["citations"] if "chunkId" in item
            ]
            active = current_evidence_ids(db, session.owner_id, scope, references)
            same_scope = active == {item["chunkId"] for item in references}
        history.append({"role": "assistant", "content": answer["content"], "sameScope": same_scope})
        if allow_web:
            history.extend({"role": "public_search", "content": query} for query in turn.get("publicQueries", []))
    return history


def refresh_history(db: Session, session: ChatSession) -> None:
    _recent_turns(db, session, refresh=True)
