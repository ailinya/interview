import asyncio
from uuid import UUID, uuid4

import pytest
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text

from app.core.config import get_settings
from test_p0_postgresql import browser, login, postgres, register  # noqa: F401


SESSIONS = "knowledge-chat/sessions"


async def sign_in(client):
    username = f"p1_{uuid4().hex[:12]}"
    registration = await register(client, username)
    assert registration.status_code == 201
    assert (await login(client, username)).status_code == 200
    return UUID(registration.json()["id"])


async def create_session(client):
    created = await client.post(SESSIONS, json={"title": "倒排索引"})
    assert created.status_code == 201
    assert created.headers["Location"] == f"/api/v1/{SESSIONS}/{created.json()['id']}"
    return f"{SESSIONS}/{created.json()['id']}"


async def create_base(client):
    created = await client.post("knowledge-bases", json={"name": "问答测试资料库"})
    assert created.status_code == 201
    return created.json()["id"]


async def submit(client, session, scope, key, question="  解释一下这个索引？  ", allow_web=False):
    return await client.post(
        f"{session}/turns",
        json={"question": question, "scope": scope, "allowWeb": allow_web},
        headers={"Idempotency-Key": key},
    )


def job_for_turn(postgres, turn_id):
    with postgres.connect() as connection:
        return connection.scalar(
            text("SELECT job_id FROM chat_turns WHERE id = :id"), {"id": turn_id}
        )


@pytest.mark.anyio
async def test_chat_sessions_are_owner_scoped(postgres):
    async with browser() as owner, browser() as outsider:
        await sign_in(owner)
        outsider_id = await sign_in(outsider)
        session = await create_session(owner)
        own = (await owner.get(SESSIONS)).json()
        assert own["items"][0]["title"] == "倒排索引"
        assert own["nextCursor"] is None
        assert (await outsider.get(SESSIONS)).json() == {"items": [], "nextCursor": None}
        assert (await outsider.get(session)).status_code == 404
        assert (await outsider.get(f"{session}/turns")).status_code == 404
        assert (await outsider.delete(session)).status_code == 404
        forged = await owner.post(SESSIONS, json={"ownerId": str(outsider_id)})
        assert forged.status_code == 422
        blocked = await owner.post(SESSIONS, json={}, headers={"Origin": "https://foreign.test"})
        assert blocked.status_code == 403
        assert (await owner.delete(session)).status_code == 204
        assert (await owner.get(session)).status_code == 404


@pytest.mark.anyio
async def test_only_one_turn_can_start_and_replay_preserves_acceptance(postgres, monkeypatch):
    from app.modules.knowledge_chat import service

    monkeypatch.setattr(service, "dispatch_job", lambda job_id: False)
    async with browser() as owner, browser() as outsider:
        await sign_in(owner)
        await sign_in(outsider)
        session = await create_session(owner)
        base_id = await create_base(owner)
        scope = {"type": "knowledge_base", "knowledgeBaseId": base_id}
        other_session = await create_session(outsider)
        forbidden = await submit(outsider, other_session, scope, "foreign")
        assert forbidden.status_code == 404
        assert forbidden.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"

        results = await asyncio.gather(
            submit(owner, session, scope, "first"),
            submit(owner, session, scope, "second"),
        )
        assert sorted(response.status_code for response in results) == [202, 409]
        success_index = next(i for i, response in enumerate(results) if response.status_code == 202)
        accepted = results[success_index]
        assert results[1 - success_index].json()["code"] == "CHAT_TURN_RUNNING"
        key = ("first", "second")[success_index]
        turn = accepted.json()
        assert turn["question"] == "  解释一下这个索引？  "
        assert turn["scope"] == scope
        assert turn["status"] == "pending"
        assert turn["allowWeb"] is False
        assert turn["answer"] is None
        assert turn["failure"] is None
        path = accepted.headers["Location"].removeprefix("/api/v1/")
        assert (await owner.get(path)).json() == turn
        replay = await submit(owner, session, scope, key)
        assert replay.json() == turn
        conflict = await submit(owner, session, scope, key, question="另一个问题")
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"
        assert (await outsider.get(path)).status_code == 404
        assert (await owner.get(f"{session}/turns")).json() == {
            "items": [turn],
            "nextCursor": None,
        }
        with postgres.connect() as connection:
            assert connection.scalar(text(
                "SELECT count(*) FROM chat_turns AS turn "
                "JOIN job_dispatches AS delivery ON delivery.job_id = turn.job_id "
                "WHERE turn.id = :id"
            ), {"id": turn["id"]}) == 1


@pytest.mark.anyio
async def test_retry_keeps_scope_question_and_web_permission_after_failure(postgres, monkeypatch):
    from app.modules.jobs.service import JobError, run_job
    from app.modules.knowledge_chat import service
    from app.workers import knowledge_chat

    monkeypatch.setattr(service, "dispatch_job", lambda job_id: False)
    calls = []

    def fake_answer(owner_id, **kwargs):
        calls.append((owner_id, kwargs))
        if len(calls) == 1:
            raise JobError("MODEL_UNAVAILABLE", "模型服务暂时不可用")
        return {
            "messageId": str(uuid4()),
            "content": "倒排索引根据词项定位文档。",
            "evidenceStatus": "not_needed",
            "citations": [],
        }

    monkeypatch.setattr(knowledge_chat, "generate_answer", fake_answer)

    async with browser() as owner:
        owner_id = await sign_in(owner)
        session = await create_session(owner)
        scope = {"type": "knowledge_base", "knowledgeBaseId": await create_base(owner)}
        accepted = await submit(owner, session, scope, "submission", allow_web=True)
        assert accepted.status_code == 202
        original = accepted.json()
        path = accepted.headers["Location"].removeprefix("/api/v1/")
        job_id = job_for_turn(postgres, original["id"])
        run_job(job_id, 1)
        failed = (await owner.get(path)).json()
        assert failed["status"] == "failed"
        assert failed["failure"]["code"] == "MODEL_UNAVAILABLE"
        assert failed["answer"] is None

        retried = await owner.post(f"{path}/retry", headers={"Idempotency-Key": "retry"})
        assert retried.status_code == 202
        assert retried.json() == original
        run_job(job_id, 2)
        finished = (await owner.get(path)).json()
        assert finished["status"] == "succeeded"
        assert finished["answer"]["content"] == "倒排索引根据词项定位文档。"
        assert finished["finishedAt"] is not None
        assert calls == [(owner_id, {
            "question": original["question"],
            "scope": scope,
            "allow_web": True,
            "history": [],
        })] * 2
        replay = await owner.post(f"{path}/retry", headers={"Idempotency-Key": "retry"})
        assert replay.json() == original
        refused = await owner.post(f"{path}/retry", headers={"Idempotency-Key": "new-retry"})
        assert refused.status_code == 409
        assert refused.json()["code"] == "INVALID_STATE"


@pytest.mark.anyio
async def test_revoked_citations_are_removed_before_history_is_read_or_reused(postgres, monkeypatch):
    from app.modules.jobs.service import run_job
    from app.modules.knowledge_chat import service
    from app.workers import knowledge_chat

    monkeypatch.setattr(service, "dispatch_job", lambda job_id: False)
    secret_excerpt = "需要在原件删除后隐藏的正文"
    doc_id, version_id, chunk_id = uuid4(), uuid4(), uuid4()
    citations = [
        {
            "id": str(uuid4()), "sourceType": "document", "title": "测试原件",
            "excerpt": secret_excerpt, "documentId": str(doc_id),
            "documentVersionId": str(version_id), "chunkId": str(chunk_id),
            "pageNumber": 1, "headingPath": ["章节"],
        },
        {
            "id": str(uuid4()), "sourceType": "web", "title": "公开资料",
            "excerpt": "网页摘要", "url": "https://example.test/article",
        },
    ]
    calls = []

    def fake_answer(owner_id, **kwargs):
        calls.append(kwargs["history"])
        if len(calls) == 1:
            return {
                "messageId": str(uuid4()), "content": secret_excerpt,
                "evidenceStatus": "supported", "citations": citations,
                "retrievalRecords": [{"source": "knowledge", "candidateCount": 1}],
            }
        return {
            "messageId": str(uuid4()), "content": "缺少可用资料。",
            "evidenceStatus": "insufficient", "citations": [],
        }

    monkeypatch.setattr(knowledge_chat, "generate_answer", fake_answer)

    async with browser() as owner:
        await sign_in(owner)
        session = await create_session(owner)
        base_id = await create_base(owner)
        scope = {"type": "knowledge_base", "knowledgeBaseId": base_id}
        with postgres.begin() as connection:
            connection.execute(text(
                "INSERT INTO documents (id, knowledge_base_id, name, original_filename, kind,"
                " media_type, size_bytes, source) VALUES (:doc, :base, '测试原件.pdf', "
                "'测试原件.pdf', 'pdf', 'application/pdf', 128, 'upload')"
            ), {"doc": doc_id, "base": base_id})

        accepted = await submit(owner, session, scope, "source-answer", allow_web=True)
        assert accepted.status_code == 202
        first_turn = accepted.json()["id"]
        path = accepted.headers["Location"].removeprefix("/api/v1/")
        run_job(job_for_turn(postgres, first_turn), 1)
        answer = (await owner.get(path)).json()["answer"]
        assert answer["citations"] == citations
        assert answer["content"] == secret_excerpt
        with postgres.begin() as connection:
            assert connection.scalar(
                text("SELECT payload FROM chat_retrieval_records WHERE turn_id = :turn"),
                {"turn": first_turn},
            ) == {"source": "knowledge", "candidateCount": 1}
            connection.execute(text("DELETE FROM documents WHERE id = :doc"), {"doc": doc_id})

        revoked = (await owner.get(path)).json()["answer"]
        assert revoked["citations"] == [citations[1]]
        assert revoked["evidenceStatus"] == "insufficient"
        assert secret_excerpt not in revoked["content"]
        assert (await owner.get(f"{session}/turns")).json()["items"][0]["answer"] == revoked
        next_turn = await submit(owner, session, scope, "follow-up", question="那这个例子呢？")
        assert next_turn.status_code == 202
        run_job(job_for_turn(postgres, next_turn.json()["id"]), 1)
        assert len(calls[1]) == 2
        assert calls[1][0]["role"] == "user"
        assert revoked["content"] == calls[1][1]["content"]
        first_page = (await owner.get(f"{session}/turns", params={"limit": 1})).json()
        assert first_page["items"][0]["id"] == first_turn
        second_page = (await owner.get(
            f"{session}/turns", params={"limit": 1, "cursor": first_page["nextCursor"]},
        )).json()
        assert second_page["items"][0]["id"] == next_turn.json()["id"]


@pytest.mark.anyio
async def test_chat_cache_recovers_from_redis_failure_and_is_removed_on_delete(postgres, monkeypatch):
    from app.modules.jobs.service import run_job
    from app.modules.knowledge_chat import service
    from app.workers import knowledge_chat

    redis_url = get_settings().redis_url
    if not redis_url:
        pytest.skip("Set REDIS_URL to verify real Redis cache refresh and eviction")
    redis = Redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=1)
    try:
        redis.ping()
    except RedisError:
        pytest.skip("Configured integration Redis is unavailable")
    monkeypatch.setattr(service, "dispatch_job", lambda job_id: False)
    histories = []

    def fake_answer(owner_id, **kwargs):
        histories.append(kwargs["history"])
        return {
            "messageId": str(uuid4()), "content": "已持久化回答",
            "evidenceStatus": "not_needed", "citations": [],
        }

    monkeypatch.setattr(knowledge_chat, "generate_answer", fake_answer)
    async with browser() as owner:
        owner_id = await sign_in(owner)
        session = await create_session(owner)
        session_id = session.rsplit("/", 1)[-1]
        key = f"zhiyu:chat:history:{owner_id}:{session_id}"
        scope = {"type": "knowledge_base", "knowledgeBaseId": await create_base(owner)}
        first = await submit(owner, session, scope, "initial", question="关于索引")
        assert first.status_code == 202
        run_job(job_for_turn(postgres, first.json()["id"]), 1)
        assert redis.exists(key) == 1

        second = await submit(owner, session, scope, "follow-up", question="那它呢？")
        assert second.status_code == 202
        with monkeypatch.context() as patch:
            def outage():
                raise RedisError("simulated Redis outage")

            patch.setattr(service, "_redis", outage)
            run_job(job_for_turn(postgres, second.json()["id"]), 1)
        assert histories[1] == [
            {"role": "user", "content": "关于索引"},
            {"role": "assistant", "content": "已持久化回答", "sameScope": True},
        ]
        assert (await owner.delete(session)).status_code == 204
        assert redis.exists(key) == 0
        redis.close()
        path = second.headers["Location"].removeprefix("/api/v1/")
        assert (await owner.get(path)).status_code == 404
        with postgres.connect() as connection:
            assert connection.scalar(
                text("SELECT count(*) FROM chat_turns WHERE session_id = :id"), {"id": session_id},
            ) == 0
            assert connection.scalar(text(
                "SELECT count(*) FROM request_idempotency WHERE owner_id = :owner AND resource = :id"
            ), {"owner": owner_id, "id": session_id}) == 0
