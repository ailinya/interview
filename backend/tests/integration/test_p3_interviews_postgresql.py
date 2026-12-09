import asyncio
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.interviews import service as interview_service
from app.modules.interviews.models import INTERVIEW_ADVANCE_KIND, Interview, InterviewAnswer, InterviewQuestionSnapshot
from app.modules.jobs.models import Job, JobDispatch
from app.modules.question_generation import service as generation_service
from app.modules.question_generation.models import GeneratedQuestion

from test_p0_postgresql import anyio_backend, browser, login, postgres, register  # noqa: F401


@pytest.mark.anyio
async def test_interview_sources_snapshot_order_and_isolate_accounts(postgres, monkeypatch):
    monkeypatch.setattr(generation_service, "dispatch_job", lambda _job_id: False)
    monkeypatch.setattr(interview_service, "dispatch_job", lambda _job_id: False)
    source = {"type": "topic", "topic": "数据库"}
    generated_ids = [uuid4(), uuid4()]

    async with browser() as owner, browser() as other, browser() as anonymous:
        for client, name in ((owner, "interviewowner"), (other, "interviewother")):
            assert (await register(client, name)).status_code == 201
            assert (await login(client, name)).status_code == 200

        new_generation = await owner.post(
            "questions/generations", json={"source": source, "count": 2, "difficulty": "medium"},
            headers={"Idempotency-Key": "interview-generation"},
        )
        assert new_generation.status_code == 202, new_generation.text
        generation_id = new_generation.json()["id"]
        from_generation = {"sourceType": "generation", "generationId": generation_id}

        async def create(client, data, key):
            return await client.post("interviews", json=data, headers={"Idempotency-Key": key})

        assert (await create(anonymous, from_generation, "anonymous")).status_code == 401
        pending = await create(owner, from_generation, "pending")
        assert pending.status_code == 409 and pending.json()["code"] == "INVALID_STATE"

        with Session(postgres) as db, db.begin():
            job = db.get(Job, UUID(generation_id))
            job.status = "succeeded"
            db.add_all(
                GeneratedQuestion(
                    id=question_id, generation_id=job.id, position=position, content={
                        "prompt": f"题目 {position}",
                        "questionType": "原理题",
                        "difficulty": "medium",
                        "knowledgePoints": ["数据库"],
                        "referenceAnswer": f"参考答案 {position}",
                        "gradingCriteria": [{"name": "准确性", "description": "说明基本原理"}],
                        "source": source,
                        "citations": [],
                    },
                )
                for position, question_id in enumerate(generated_ids, 1)
            )

        ids = [str(question_id) for question_id in generated_ids]
        unreadable = await create(other, from_generation, "other-generation")
        assert unreadable.status_code == 404 and unreadable.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
        invalid_ids = {"questionIds": [str(uuid4())]}
        unreadable = await create(owner, {**from_generation, **invalid_ids}, "unknown-question")
        assert unreadable.status_code == 404 and unreadable.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
        for field in ([], None, [ids[0], ids[0]]):
            assert (await create(owner, {**from_generation, "questionIds": field}, "invalid")).status_code == 422

        all_questions = await create(owner, from_generation, "all-generation")
        assert all_questions.status_code == 201, all_questions.text
        assert [question["sourceQuestionId"] for question in all_questions.json()["questions"]] == ids
        reversed_generation = {**from_generation, "questionIds": ids[::-1]}
        first, replay = await asyncio.gather(
            create(owner, reversed_generation, "reverse-generation"),
            create(owner, reversed_generation, "reverse-generation"),
        )
        assert first.status_code == replay.status_code == 201
        assert first.json() == replay.json()
        generated_interview = first.json()
        assert generated_interview["title"] == "数据库"
        assert [question["sourceQuestionId"] for question in generated_interview["questions"]] == ids[::-1]
        assert generated_interview["currentQuestionId"] == generated_interview["questions"][0]["id"]
        assert generated_interview["answers"] == []
        assert generated_interview["answeredCount"] == 0
        assert set(generated_interview["questions"][0]) == {
            "id", "sourceQuestionId", "position", "prompt", "questionType", "difficulty",
        }
        assert (await create(owner, from_generation, "reverse-generation")).status_code == 409

        question_set = await owner.post(
            "question-sets", json={"name": "复习题集", "questionIds": ids[::-1]},
            headers={"Idempotency-Key": "interview-set"},
        )
        assert question_set.status_code == 201, question_set.text
        saved_ids = [question["id"] for question in question_set.json()["questions"]]
        set_id = question_set.json()["id"]
        from_set = {"sourceType": "question_set", "questionSetId": set_id}
        from_saved = {"sourceType": "saved_questions", "questionIds": saved_ids[::-1]}
        for data in (from_set, from_saved):
            denied = await create(other, data, "foreign")
            assert denied.status_code == 404 and denied.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
        saved_interview = await create(owner, from_saved, "from-saved")
        assert saved_interview.status_code == 201, saved_interview.text
        assert [question["sourceQuestionId"] for question in saved_interview.json()["questions"]] == saved_ids[::-1]
        session = await create(owner, from_set, "from-set")
        assert session.status_code == 201, session.text
        snapshot = session.json()
        session_id = snapshot["id"]
        assert snapshot["title"] == "复习题集"
        assert snapshot["questionSetId"] == set_id
        assert [question["sourceQuestionId"] for question in snapshot["questions"]] == saved_ids
        assert session.headers["Location"] == f"/api/v1/interviews/{session_id}"

        changed_question = await owner.patch(f"saved-questions/{saved_ids[0]}", json={"prompt": "更新后的题目"})
        assert changed_question.status_code == 200
        changed_set = await owner.patch(
            f"question-sets/{set_id}", json={"name": "已调整题集", "questionIds": saved_ids[::-1]},
        )
        assert changed_set.status_code == 200
        assert (await owner.get(f"interviews/{session_id}")).json() == snapshot
        assert (await other.get(f"interviews/{session_id}")).status_code == 404
        assert (await owner.delete(f"question-sets/{set_id}")).status_code == 204
        assert (await owner.get(f"interviews/{session_id}")).json() == snapshot
        assert (await create(owner, from_set, "from-set")).json() == snapshot

        history = await owner.get("interviews", params={"questionSetId": set_id, "status": "in_progress"})
        assert [item["id"] for item in history.json()["items"]] == [session_id]
        first_page = (await owner.get("interviews", params={"limit": 1})).json()
        second_page = (await owner.get("interviews", params={"limit": 1, "cursor": first_page["nextCursor"]})).json()
        assert first_page["items"][0]["id"] != second_page["items"][0]["id"]
        assert (await other.get("interviews")).json()["items"] == []
        assert (await other.get("interviews", params={"cursor": first_page["nextCursor"]})).status_code == 422

        with Session(postgres) as db:
            row = db.get(Interview, UUID(session_id))
            stored = list(db.scalars(select(InterviewQuestionSnapshot).where(
                InterviewQuestionSnapshot.interview_id == row.id,
            ).order_by(InterviewQuestionSnapshot.position)))
            assert row.thread_id == f"interview:{session_id}"
            assert [item.content["referenceAnswer"] for item in stored] == ["参考答案 2", "参考答案 1"]
            assert stored[0].content["gradingCriteria"][0]["name"] == "准确性"
            assert stored[0].content["source"] == source
            events = list(db.scalars(select(Job).where(
                Job.kind == INTERVIEW_ADVANCE_KIND,
                Job.payload["interviewId"].as_string() == session_id,
            )))
            assert len(events) == 1 and db.get(JobDispatch, (events[0].id, 1)) is not None


@pytest.mark.anyio
async def test_interview_text_answer_replay_and_resume_are_independent_of_dispatch(postgres, monkeypatch):
    interview_id, other_interview_id = uuid4(), uuid4()
    question_ids = [uuid4(), uuid4()]
    other_question_id = uuid4()
    dispatched = []

    def dispatch_after_commit(event_id):
        with Session(postgres) as db:
            job = db.get(Job, event_id)
            assert job.kind == INTERVIEW_ADVANCE_KIND
            assert job.payload == {"interviewId": str(interview_id)}
            assert db.get(JobDispatch, (event_id, 1)) is not None
            answers = list(db.scalars(select(InterviewAnswer).where(InterviewAnswer.interview_id == interview_id)))
            dispatched.append({answer.interview_question_id for answer in answers})
        return False

    monkeypatch.setattr(interview_service, "dispatch_job", dispatch_after_commit)
    async with browser() as owner, browser() as other:
        assert (await register(owner, "answerowner")).status_code == 201
        authenticated = await login(owner, "answerowner")
        owner_id = UUID(authenticated.json()["user"]["id"])
        assert (await register(other, "answerother")).status_code == 201
        assert (await login(other, "answerother")).status_code == 200

        with Session(postgres) as db, db.begin():
            db.add_all([
                Interview(id=interview_id, owner_id=owner_id, title="模拟面试", question_count=2),
                Interview(id=other_interview_id, owner_id=owner_id, title="另一个场次", question_count=1),
            ])
            db.flush()
            for session_id, ids in ((interview_id, question_ids), (other_interview_id, [other_question_id])):
                db.add_all(
                    InterviewQuestionSnapshot(
                        id=question_id, interview_id=session_id, position=position, source_question_id=uuid4(),
                        content={"prompt": f"题目 {position}", "questionType": "原理题", "difficulty": "medium"},
                    )
                    for position, question_id in enumerate(ids, 1)
                )

        def answer_path(question_id):
            return f"interviews/{interview_id}/questions/{question_id}/answer"

        first_path, second_path = map(answer_path, question_ids)
        text_answer = {"mode": "text", "text": " 文字回答。 "}
        assert (await other.put(first_path, json=text_answer)).status_code == 404
        assert (await owner.put(answer_path(other_question_id), json=text_answer)).status_code == 404
        assert (await owner.put(first_path, json={"mode": "text", "text": " "})).status_code == 422
        unavailable_audio = await owner.put(first_path, json={"mode": "audio", "audioId": str(uuid4())})
        assert unavailable_audio.status_code == 404
        assert unavailable_audio.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"

        later = await owner.put(second_path, json=text_answer)
        assert later.status_code == 201, later.text
        detail_path = f"interviews/{interview_id}"
        detail = (await owner.get(detail_path)).json()
        assert detail["currentQuestionId"] == str(question_ids[0])
        assert detail["answeredCount"] == 1 and [item["id"] for item in detail["answers"]] == [later.json()["id"]]

        responses = await asyncio.gather(owner.put(first_path, json=text_answer), owner.put(first_path, json=text_answer))
        assert sorted(response.status_code for response in responses) == [200, 201]
        assert responses[0].json() == responses[1].json()
        created = next(response for response in responses if response.status_code == 201)
        answer = created.json()
        answer_url = f"answers/{answer['id']}"
        assert created.headers["Location"] == f"/api/v1/{answer_url}"
        assert answer["text"] == text_answer["text"] and answer["textSource"] == "typed"
        assert answer["status"] == "ready" and answer["transcriptionJobId"] is None
        conflict = await owner.put(first_path, json={"mode": "text", "text": "其他文字"})
        assert conflict.status_code == 409 and conflict.json()["code"] == "ANSWER_ALREADY_SUBMITTED"
        assert (await owner.get(answer_url)).json() == answer
        assert (await other.get(answer_url)).status_code == 404

        detail = (await owner.get(detail_path)).json()
        assert detail["currentQuestionId"] is None and detail["answeredCount"] == 2
        assert [item["interviewQuestionId"] for item in detail["answers"]] == list(map(str, question_ids))
        history = (await owner.get("interviews")).json()["items"]
        assert next(item for item in history if item["id"] == str(interview_id))["answeredCount"] == 2
        assert dispatched == [{question_ids[1]}, set(question_ids)]
