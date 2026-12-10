import json
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.ai.models import qwen
from app.modules.documents.models import Document, DocumentChunk, DocumentVersion
from app.modules.jobs.service import JobError, run_job
from app.modules.question_generation import service
from app.modules.retrieval import service as retrieval
from app.modules.saved_questions.models import QuestionSet

from p3_fixtures import seed_legacy_generation
from test_p0_postgresql import browser, login, postgres, register  # noqa: F401


def draft(prompt, citation_numbers=()):
    return {
        "prompt": prompt, "questionType": "简答", "knowledgePoints": ["事务"],
        "referenceAnswer": "事务是一个有边界的操作单元。",
        "gradingCriteria": [{"name": "完整", "description": "说明事务边界"}],
        "citationNumbers": list(citation_numbers),
    }


async def start(http, key, *, source, position_id, candidate_id, count=1):
    return await http.post("questions/generations", json={
        "source": source, "count": count, "difficulty": "medium",
        "positionId": str(position_id), "candidateId": str(candidate_id),
    }, headers={"Idempotency-Key": key})


@pytest.mark.anyio
async def test_topic_generation_retry_and_ordered_question_library(postgres, monkeypatch):
    monkeypatch.setattr(service, "dispatch_job", lambda _: False)
    attempts = []

    def response(schema, messages, **_):
        attempts.append(messages)
        if len(attempts) == 1:
            raise JobError("MODEL_TIMEOUT", "超时")
        if len(attempts) == 2:
            return schema.model_validate({"questions": [draft("什么是事务？"), draft("什么是事务?")]})
        return schema.model_validate({"questions": [draft("什么是事务？"), draft("说说隔离性？")]})

    monkeypatch.setattr(qwen, "structured_response", response)
    async with browser() as owner, browser() as other:
        for client, name in [(owner, "questionowner"), (other, "questionother")]:
            assert (await register(client, name)).status_code == 201
            assert (await login(client, name)).status_code == 200
        generation_id = str(await seed_legacy_generation(postgres, owner, {"type": "topic", "topic": "数据库事务"}, 2))
        path = f"questions/generations/{generation_id}"
        assert (await other.get(path)).status_code == 404
        run_job(UUID(generation_id), 1)
        failed = (await owner.get(path)).json()
        assert (failed["status"], failed["failure"]["code"]) == ("failed", "MODEL_TIMEOUT")
        retried = await owner.post(f"{path}/retry", headers={"Idempotency-Key": "retry"})
        assert retried.status_code == 202, retried.text
        run_job(UUID(generation_id), 2)
        run_job(UUID(generation_id), 2)
        result = (await owner.get(path)).json()
        assert result["status"] == "succeeded", result
        assert len(attempts) == 3
        first, second = result["questions"]
        assert first["citations"] == second["citations"] == []
        assert first["difficulty"] == second["difficulty"] == "medium"
        assert (await other.post("saved-questions", json={"questionId": first["id"]},
                                 headers={"Idempotency-Key": "save"})).status_code == 404
        saved = await owner.post("saved-questions", json={"questionId": first["id"]},
                                 headers={"Idempotency-Key": "save"})
        assert saved.status_code == 201, saved.text
        repeated = await owner.post("saved-questions", json={"questionId": first["id"]},
                                    headers={"Idempotency-Key": "another-save"})
        assert repeated.status_code == 200 and repeated.json() == saved.json()
        saved_id = saved.json()["id"]
        filtered = await owner.get("saved-questions", params={
            "sourceType": "topic", "knowledgePoint": "事务", "difficulty": "medium", "questionType": "简答", "q": "事务",
        })
        assert filtered.json()["items"] == [saved.json()]
        changed = await owner.patch(f"saved-questions/{saved_id}", json={"prompt": "请解释事务边界"})
        assert changed.json()["prompt"] == "请解释事务边界"
        assert (await owner.get(path)).json()["questions"][0] == first
        rejected_set = await owner.post("question-sets", json={
            "name": "含越权题目", "questionIds": [second["id"], str(uuid4())],
        }, headers={"Idempotency-Key": "reject"})
        assert rejected_set.status_code == 404
        assert len((await owner.get("saved-questions")).json()["items"]) == 1
        question_set = await owner.post("question-sets", json={
            "name": "数据库练习", "questionIds": [second["id"], saved_id],
        }, headers={"Idempotency-Key": "create-set"})
        assert question_set.status_code == 201, question_set.text
        detail = question_set.json()
        set_path = f"question-sets/{detail['id']}"
        assert (await other.get(set_path)).status_code == 404
        assert [item["prompt"] for item in detail["questions"]] == ["说说隔离性？", "请解释事务边界"]
        assert (await owner.delete(f"saved-questions/{saved_id}")).json()["code"] == "QUESTION_IN_USE"
        reordered = await owner.patch(set_path, json={
            "name": "重排", "questionIds": [saved_id, detail["questions"][0]["id"]],
        })
        assert reordered.status_code == 200, reordered.text
        assert [item["prompt"] for item in reordered.json()["questions"]] == ["请解释事务边界", "说说隔离性？"]
        assert (await owner.get(set_path)).json() == reordered.json()
        assert (await owner.get("question-sets", params={"q": "重排"})).json()["items"][0]["questionCount"] == 2
        assert (await owner.delete(set_path)).status_code == 204
        assert (await owner.delete(f"saved-questions/{saved_id}")).status_code == 204


@pytest.mark.anyio
async def test_document_question_revalidates_published_evidence(postgres, monkeypatch):
    monkeypatch.setattr(service, "dispatch_job", lambda _: False)
    monkeypatch.setattr(service, "get_generation_context", lambda *_: SimpleNamespace(
        position_name="后端工程师", requirements="理解事务隔离", responsibilities="维护订单服务",
        resume_text="曾开发订单服务。联系地址 test@example.com。",
    ))
    async with browser() as owner, browser() as other:
        for client, name in [(owner, "questionsourceowner"), (other, "questionsourceother")]:
            assert (await register(client, name)).status_code == 201
            assert (await login(client, name)).status_code == 200
        base_id = UUID((await owner.post("knowledge-bases", json={"name": "出题资料"})).json()["id"])
        document_id, version_id, chunk_id = uuid4(), uuid4(), uuid4()
        with Session(postgres) as db, db.begin():
            document = Document(
                id=document_id, knowledge_base_id=base_id, name="事务说明", original_filename="事务.md",
                kind="markdown", media_type="text/markdown", size_bytes=200, source="upload",
                processing_status="ready",
            )
            db.add(document)
            db.flush()
            db.add(DocumentVersion(id=version_id, document_id=document_id, published_at=datetime.now(timezone.utc)))
            db.flush()
            db.add(DocumentChunk(
                id=chunk_id, document_id=document_id, document_version_id=version_id, knowledge_base_id=base_id,
                content="事务的原子性要求要么全部成功，要么全部回滚。", chunk_index=0,
                heading_path=["事务"], source_metadata={},
            ))
            document.published_version_id = version_id

        def search(owner_id, scope, query):
            assert "后端工程师" in query and "理解事务隔离" in query and "维护订单服务" in query
            with Session(postgres) as db:
                rows = retrieval._authorized_chunks(db, owner_id, scope, [chunk_id])
                return [retrieval._citation(*row) for row in rows]

        monkeypatch.setattr(retrieval, "knowledge_search", search)
        source = {"type": "document", "documentId": str(document_id)}
        context_ids = {"position_id": uuid4(), "candidate_id": uuid4()}
        assert (await start(other, "cross", source=source, **context_ids)).status_code == 404
        accepted = await start(owner, "document-good", source=source, **context_ids)
        assert accepted.status_code == 202, accepted.text
        assert accepted.headers["Location"] == f"/api/v1/questions/generations/{accepted.json()['id']}"
        assert (await start(owner, "document-good", source=source, **context_ids)).json() == accepted.json()
        assert (await start(owner, "document-good", source=source, count=2, **context_ids)).status_code == 409
        first_id = UUID(accepted.json()["id"])

        def generate(schema, messages, **_):
            payload = json.loads(messages[1][1])
            assert payload["position"]["name"] == "后端工程师"
            assert "曾开发订单服务" in payload["resume"] and "@example.com" not in payload["resume"]
            assert "原子性" in payload["evidence"][0]["excerpt"]
            return schema.model_validate({"questions": [draft("什么是原子性？", [1])]})

        monkeypatch.setattr(qwen, "structured_response", generate)
        run_job(first_id, 1)
        result = (await owner.get(f"questions/generations/{first_id}")).json()
        assert result["questions"][0]["citations"][0]["documentVersionId"] == str(version_id), result

        def unpublish(schema, *_args, **_kwargs):
            with Session(postgres) as db, db.begin():
                db.scalar(select(Document).where(Document.id == document_id)).published_version_id = None
            return schema.model_validate({"questions": [draft("什么是原子性？", [1])]})

        monkeypatch.setattr(qwen, "structured_response", unpublish)
        second = await start(owner, "document-changed", source=source, **context_ids)
        second_id = UUID(second.json()["id"])
        run_job(second_id, 1)
        failed = (await owner.get(f"questions/generations/{second_id}")).json()
        assert failed["status"] == "failed" and failed["failure"]["code"] == "EVIDENCE_CHANGED", failed
        reread = (await owner.get(f"questions/generations/{first_id}")).json()
        assert reread["questions"][0]["citations"] == []


@pytest.mark.anyio
async def test_question_set_reads_stay_coherent_during_delete(postgres, monkeypatch):
    monkeypatch.setattr(service, "dispatch_job", lambda _: False)
    monkeypatch.setattr(qwen, "structured_response", lambda schema, *_args, **_kwargs:
                        schema.model_validate({"questions": [draft("什么是事务？")]}))
    async with browser() as owner:
        assert (await register(owner, "questionsetconcurrent")).status_code == 201
        assert (await login(owner, "questionsetconcurrent")).status_code == 200
        generation_id = await seed_legacy_generation(postgres, owner, {"type": "topic", "topic": "数据库事务"}, 1)
        run_job(generation_id, 1)
        question_id = (await owner.get(f"questions/generations/{generation_id}")).json()["questions"][0]["id"]
        for route in ("detail", "list"):
            response = await owner.post("question-sets", json={
                "name": route, "questionIds": [question_id],
            }, headers={"Idempotency-Key": route})
            assert response.status_code == 201
            set_id = UUID(response.json()["id"])
            concurrent_outcome = []

            def try_concurrent_delete(conn, _cursor, statement, _parameters, _context, _executemany):
                if (concurrent_outcome or conn.engine.url != postgres.url
                        or not (statement.startswith("SELECT") and "FROM question_sets" in statement)):
                    return
                concurrent_outcome.append("attempted")
                try:
                    with Session(postgres) as writer, writer.begin():
                        writer.execute(select(QuestionSet.id).where(QuestionSet.id == set_id).with_for_update(nowait=True))
                        writer.execute(delete(QuestionSet).where(QuestionSet.id == set_id))
                except OperationalError as error:
                    assert error.orig.sqlstate == "55P03"
                    concurrent_outcome.append("locked")
                else:
                    concurrent_outcome.append("deleted")

            event.listen(Engine, "after_cursor_execute", try_concurrent_delete)
            try:
                if route == "detail":
                    read = await owner.get(f"question-sets/{set_id}")
                    assert concurrent_outcome == ["attempted", "deleted"]
                    assert read.status_code == 200 and read.json()["questionCount"] == 1
                else:
                    read = await owner.get("question-sets", params={"q": route})
                    assert concurrent_outcome == ["attempted", "locked"]
                    assert read.status_code == 200 and read.json()["items"][0]["questionCount"] == 1
            finally:
                event.remove(Engine, "after_cursor_execute", try_concurrent_delete)
            if route == "list":
                assert (await owner.delete(f"question-sets/{set_id}")).status_code == 204
