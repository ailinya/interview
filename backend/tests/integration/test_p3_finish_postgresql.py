import asyncio
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.interviews import service, transcription
from app.modules.interviews.models import (
    EVALUATION_KIND, INTERVIEW_ADVANCE_KIND, Interview, InterviewAnswer, InterviewAudio, InterviewEvaluation,
    InterviewQuestionSnapshot,
)
from app.modules.jobs.models import Job, JobDispatch
from app.workers import transcription as transcription_worker

from test_p0_postgresql import anyio_backend, browser, postgres  # noqa: F401
from test_p3_audio_postgresql import _account


def seed_interview(engine, owner_id):
    interview_id = uuid4()
    question_ids = [uuid4(), uuid4()]
    with Session(engine) as db, db.begin():
        db.add(Interview(id=interview_id, owner_id=owner_id, title="模拟面试", question_count=2))
        db.flush()
        db.add_all(
            InterviewQuestionSnapshot(
                id=question_id, interview_id=interview_id, source_question_id=uuid4(), position=number,
                content={
                    "prompt": f"第 {number} 题",
                    "questionType": "原理题",
                    "difficulty": "medium",
                    "referenceAnswer": f"第 {number} 题参考答案",
                    "gradingCriteria": [{"name": "准确性", "description": "说明基本原理"}],
                    "knowledgePoints": ["数据库"],
                    "source": {"type": "topic", "topic": "数据库"},
                    "citations": [],
                },
            )
            for number, question_id in enumerate(question_ids, 1)
        )
    return interview_id, question_ids


def seed_failed_audio_answer(engine, owner_id, interview_id, question_id):
    now = datetime.now(timezone.utc)
    audio_id, answer_id = uuid4(), uuid4()
    with Session(engine) as db, db.begin():
        db.add(InterviewAudio(
            id=audio_id, owner_id=owner_id, interview_id=interview_id, interview_question_id=question_id,
            object_key=f"unused/test/{audio_id}", content_type="audio/webm", size_bytes=64, duration_ms=500,
            submitted_at=now, ready_at=now,
        ))
        db.flush()
        db.add(InterviewAnswer(
            id=answer_id, interview_id=interview_id, interview_question_id=question_id,
            mode="audio", audio_id=audio_id, status="transcription_failed",
            failure={"code": "TRANSCRIPTION_UNAVAILABLE", "message": "转写暂不可用", "retryable": True},
            submitted_at=now, updated_at=now,
        ))
    return answer_id


@pytest.mark.anyio
async def test_finish_rejects_missing_answers_and_reuses_the_unique_evaluation(postgres, monkeypatch):
    dispatched = []
    monkeypatch.setattr(service, "dispatch_job", dispatched.append)
    async with browser() as owner, browser() as other:
        owner_id = await _account(owner, "finishowner")
        await _account(other, "finishother")
        interview_id, questions = seed_interview(postgres, owner_id)
        path = f"interviews/{interview_id}"
        finish = f"{path}/finish"
        assert (await other.post(finish)).status_code == 404
        incomplete = await owner.post(finish)
        assert incomplete.status_code == 409 and incomplete.json()["code"] == "ANSWERS_MISSING"
        assert not dispatched

        for question_id, answer in zip(questions, ("甲", "乙")):
            response = await owner.put(f"{path}/questions/{question_id}/answer", json={"mode": "text", "text": answer})
            assert response.status_code == 201, response.text

        results = await asyncio.gather(owner.post(finish), owner.post(finish))
        assert all(row.status_code == 202 for row in results)
        first, replay = (row.json() for row in results)
        assert first["status"] == "evaluating"
        assert first["evaluationId"] == replay["evaluationId"]
        assert first["finishRequestedAt"] == replay["finishRequestedAt"]
        assert results[0].headers["location"] == f"/api/v1/{path}"
        assert (await owner.get(path)).json()["evaluationId"] == first["evaluationId"]

        evaluation_id = UUID(first["evaluationId"])
        with Session(postgres) as db:
            evaluation = db.get(InterviewEvaluation, evaluation_id)
            frozen = evaluation.frozen_input["questions"]
            assert [item["interviewQuestionId"] for item in frozen] == list(map(str, questions))
            assert [item["text"] for item in frozen] == ["甲", "乙"]
            assert frozen[0]["referenceAnswer"] == "第 1 题参考答案"
            assert frozen[0]["gradingCriteria"][0]["name"] == "准确性"
            assert frozen[0]["answerUpdatedAt"]
            assert db.get(Job, evaluation_id).kind == EVALUATION_KIND
            assert db.get(JobDispatch, (evaluation_id, 1)) is not None
            kinds = [db.get(Job, job_id).kind for job_id in dispatched]
            assert kinds.count(EVALUATION_KIND) == 1 and kinds.count(INTERVIEW_ADVANCE_KIND) == 3

        for status in ("evaluation_failed", "completed"):
            with Session(postgres) as db, db.begin():
                db.get(Interview, interview_id).status = status
            terminal = await owner.post(finish)
            assert terminal.status_code == 200 and terminal.json()["status"] == status
            assert terminal.json()["evaluationId"] == str(evaluation_id)


@pytest.mark.anyio
async def test_finish_waits_after_transcription_failure_and_freezes_the_concurrent_correction(postgres, monkeypatch):
    dispatched = []
    for module in (service, transcription):
        monkeypatch.setattr(module, "dispatch_job", dispatched.append)
    async with browser() as owner:
        owner_id = await _account(owner, "finishrevision")
        interview_id, (first, second) = seed_interview(postgres, owner_id)
        answer_id = seed_failed_audio_answer(postgres, owner_id, interview_id, second)
        path = f"interviews/{interview_id}"
        answer = await owner.put(f"{path}/questions/{first}/answer", json={"mode": "text", "text": "已作答"})
        assert answer.status_code == 201
        finish = f"{path}/finish"
        waiting = await owner.post(finish)
        assert waiting.status_code == 202 and waiting.json()["status"] == "awaiting_transcripts"
        assert waiting.json()["evaluationId"] is None

        transcript = f"answers/{answer_id}/transcript"
        corrected, completed_request = await asyncio.gather(
            owner.put(transcript, json={"text": "用户确认的转写文本"}),
            owner.post(finish),
        )
        assert corrected.status_code == 200 and completed_request.status_code == 202
        detail = (await owner.get(path)).json()
        assert detail["status"] == "evaluating"
        assert detail["finishRequestedAt"] == waiting.json()["finishRequestedAt"]
        evaluation_id = UUID(detail["evaluationId"])
        with Session(postgres) as db:
            rows = list(db.scalars(select(InterviewEvaluation).where(InterviewEvaluation.interview_id == interview_id)))
            assert [row.id for row in rows] == [evaluation_id]
            frozen = rows[0].frozen_input["questions"][1]
            assert frozen["answerId"] == str(answer_id)
            assert frozen["text"] == "用户确认的转写文本" and frozen["textSource"] == "corrected"
            assert sum(db.get(Job, job_id).kind == EVALUATION_KIND for job_id in dispatched) == 1
        forbidden = await owner.put(transcript, json={"text": "冻结后尝试修改"})
        assert forbidden.status_code == 409 and forbidden.json()["code"] == "EVALUATION_INPUT_LOCKED"


@pytest.mark.anyio
async def test_finish_and_final_asr_callback_enqueue_one_evaluation(postgres, monkeypatch):
    dispatched = []
    for module in (service, transcription_worker):
        monkeypatch.setattr(module, "dispatch_job", dispatched.append)
    async with browser() as owner:
        owner_id = await _account(owner, "finishaudio")
        interview_id, (first, second) = seed_interview(postgres, owner_id)
        audio_answer_id = seed_failed_audio_answer(postgres, owner_id, interview_id, second)
        with Session(postgres) as db, db.begin():
            transcription_id = transcription.enqueue_transcription(db, db.get(InterviewAnswer, audio_answer_id))
            db.get(Job, transcription_id).status = "running"

        interview_path = f"interviews/{interview_id}"
        result = await owner.put(
            f"{interview_path}/questions/{first}/answer", json={"mode": "text", "text": "第一题"},
        )
        assert result.status_code == 201
        finish, callback = await asyncio.gather(
            owner.post(f"{interview_path}/finish"),
            asyncio.to_thread(
                transcription_worker._complete,
                postgres, transcription_id, 1, owner_id, audio_answer_id, "语音转写", None,
            ),
        )
        assert finish.status_code == 202 and callback
        detail = (await owner.get(interview_path)).json()
        assert detail["status"] == "evaluating" and detail["evaluationId"]
        with Session(postgres) as db:
            evaluation = db.scalar(select(InterviewEvaluation).where(InterviewEvaluation.interview_id == interview_id))
            assert str(evaluation.id) == detail["evaluationId"]
            frozen = evaluation.frozen_input["questions"][1]
            assert frozen["text"] == "语音转写" and frozen["textSource"] == "asr"
            assert dispatched.count(evaluation.id) == 1
