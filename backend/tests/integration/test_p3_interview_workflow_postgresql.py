from uuid import UUID, uuid4

import pytest
from psycopg import OperationalError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.infrastructure.database.checkpoints import postgres_checkpointer
from app.modules.interviews import service as interviews
from app.modules.interviews.models import INTERVIEW_ADVANCE_KIND, Interview, InterviewAnswer
from app.modules.interviews.workflow import compile_interview
from app.modules.jobs.models import Job, JobDispatch
from app.modules.jobs.service import run_job
from app.modules.question_generation import service as generations
from app.modules.question_generation.models import GeneratedQuestion
from app.workers import interviews as worker

from test_p0_postgresql import anyio_backend, browser, login, postgres, register  # noqa: F401


def _advance_events(engine, interview_id: UUID) -> list[UUID]:
    with Session(engine) as db:
        return list(db.scalars(select(Job.id).where(
            Job.kind == INTERVIEW_ADVANCE_KIND, Job.payload["interviewId"].as_string() == str(interview_id),
        ).order_by(Job.created_at, Job.id)))


def _snapshot(interview_id: UUID):
    with postgres_checkpointer(get_settings().database_url) as saver:
        return compile_interview(saver).get_state({"configurable": {"thread_id": f"interview:{interview_id}"}})


@pytest.mark.anyio
async def test_interview_outbox_resumes_after_worker_interruption(postgres, monkeypatch):
    monkeypatch.setattr(generations, "dispatch_job", lambda _: False)
    monkeypatch.setattr(interviews, "dispatch_job", lambda _: False)
    source = {"type": "topic", "topic": "数据库"}
    with_generated = {"source": source, "count": 2, "difficulty": "medium"}
    async with browser() as owner:
        assert (await register(owner, "interviewworkflowowner")).status_code == 201
        assert (await login(owner, "interviewworkflowowner")).status_code == 200
        generation = await owner.post(
            "questions/generations", json=with_generated, headers={"Idempotency-Key": "graph-questions"},
        )
        assert generation.status_code == 202
        generation_id = UUID(generation.json()["id"])
        with Session(postgres) as db, db.begin():
            db.get(Job, generation_id).status = "succeeded"
            db.add_all(GeneratedQuestion(
                id=uuid4(), generation_id=generation_id, position=position, content={
                    "prompt": f"题目 {position}", "questionType": "原理题", "difficulty": "medium",
                    "knowledgePoints": ["事务"], "referenceAnswer": "说明事务",
                    "gradingCriteria": [{"name": "准确性", "description": "说明原理"}],
                    "source": source, "citations": [],
                },
            ) for position in (1, 2))
        created = await owner.post("interviews", json={
            "sourceType": "generation", "generationId": str(generation_id),
        }, headers={"Idempotency-Key": "graph-interview"})
        assert created.status_code == 201, created.text
        interview_id = UUID(created.json()["id"])
        first, second = [question["id"] for question in created.json()["questions"]]

        async def answer(question_id):
            return await owner.put(
                f"interviews/{interview_id}/questions/{question_id}/answer",
                json={"mode": "text", "text": "事务具备原子性"},
            )

        second_response = await answer(second)
        assert second_response.status_code == 201, second_response.text
        created_event, second_event = _advance_events(postgres, interview_id)
        run_job(second_event, 1)
        snapshot = _snapshot(interview_id)
        assert snapshot.next == ("await_answer",)
        assert snapshot.interrupts[0].value == {"questionId": first}
        prepared_checkpoint = snapshot.config["configurable"]["checkpoint_id"]

        def temporary_database_failure(*_):
            raise OperationalError("临时连接失败")

        with monkeypatch.context() as process:
            process.setattr(worker, "_process_interview_advance", temporary_database_failure)
            run_job(created_event, 1)
        with Session(postgres) as db:
            job = db.get(Job, created_event)
            assert (job.status, job.attempt) == ("pending", 2)
            assert db.get(JobDispatch, (created_event, 2)).published_at is None
        run_job(created_event, 2)
        assert _snapshot(interview_id).config["configurable"]["checkpoint_id"] == prepared_checkpoint

        first_response = await answer(first)
        assert first_response.status_code == 201, first_response.text
        first_event = _advance_events(postgres, interview_id)[-1]
        original_advance = worker.advance_interview

        def interrupt_after_first(graph, config, question_ids, answers, **_):
            original_advance(graph, config, question_ids, {first: answers[first]}, finish_ready=False)
            raise KeyboardInterrupt()

        with monkeypatch.context() as process:
            process.setattr(worker, "advance_interview", interrupt_after_first)
            with pytest.raises(KeyboardInterrupt):
                run_job(first_event, 1)
        assert _snapshot(interview_id).interrupts[0].value == {"questionId": second}
        with Session(postgres) as db:
            assert db.get(Job, first_event).status == "running"
            completed = dict(db.execute(select(InterviewAnswer.interview_question_id, InterviewAnswer.id)
                                        .where(InterviewAnswer.interview_id == interview_id)).all())
            assert db.get(Interview, interview_id).thread_id == f"interview:{interview_id}"

        run_job(first_event, 1)
        run_job(first_event, 1)
        resumed = _snapshot(interview_id)
        assert resumed.next == ("await_finish",)
        assert resumed.values["answer_ids"] == [str(completed[UUID(first)]), str(completed[UUID(second)])]
        assert (await owner.get(f"interviews/{interview_id}")).json()["answeredCount"] == 2
        with Session(postgres) as db:
            assert db.get(Job, first_event).status == "succeeded"
