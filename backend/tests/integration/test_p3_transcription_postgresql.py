import asyncio
from datetime import datetime, timedelta, timezone
from threading import Event
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.ai.models import asr
from app.infrastructure.storage import rustfs
from app.modules.interviews import service as interviews, transcription
from app.modules.interviews.models import INTERVIEW_ADVANCE_KIND, Interview, InterviewAudio
from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, run_job
from app.modules.question_generation import service as generations
from app.modules.question_generation.models import GeneratedQuestion
from app.workers import transcription as worker

from test_p0_postgresql import anyio_backend, browser, login, postgres, register  # noqa: F401


@pytest.mark.anyio
async def test_transcription_retry_uses_same_audio_and_protects_correction(postgres, monkeypatch):
    for service in (generations, interviews, transcription, worker):
        monkeypatch.setattr(service, "dispatch_job", lambda _: False)
    original_keys = []
    started = Event()
    allow_result = Event()

    def download(key, path):
        original_keys.append(key)
        path.write_bytes(b"synthetic audio")

    def recognize(path):
        assert path.read_bytes() == b"synthetic audio"
        if len(original_keys) == 1:
            raise JobError("ASR_TIMEOUT", "临时转写超时")
        if len(original_keys) == 2:
            started.set()
            assert allow_result.wait(10)
            return "迟到的自动转写"
        return "独立语音识别成功"

    monkeypatch.setattr(rustfs, "download_object", download)
    monkeypatch.setattr(asr, "transcribe_audio", recognize)
    source = {"type": "topic", "topic": "数据库"}
    async with browser() as owner, browser() as other:
        for client, name in [(owner, "transcriptionowner"), (other, "transcriptionforeign")]:
            assert (await register(client, name)).status_code == 201
            assert (await login(client, name)).status_code == 200
        generation = await owner.post("questions/generations", json={
            "source": source, "count": 2, "difficulty": "medium",
        }, headers={"Idempotency-Key": "asr-generation"})
        assert generation.status_code == 202
        generation_id = UUID(generation.json()["id"])
        with Session(postgres) as db, db.begin():
            db.get(Job, generation_id).status = "succeeded"
            db.add_all(GeneratedQuestion(
                generation_id=generation_id, position=position, content={
                    "prompt": f"题目 {position}", "questionType": "原理题", "difficulty": "medium",
                    "knowledgePoints": ["事务"], "referenceAnswer": "说明事务",
                    "gradingCriteria": [{"name": "准确性", "description": "说明原理"}],
                    "source": source, "citations": [],
                },
            ) for position in (1, 2))
        created = await owner.post("interviews", json={
            "sourceType": "generation", "generationId": str(generation_id),
        }, headers={"Idempotency-Key": "asr-session"})
        assert created.status_code == 201
        interview_id = UUID(created.json()["id"])
        question_ids = [question["id"] for question in created.json()["questions"]]

        async def submit_audio(question_id, object_key):
            audio_id = uuid4()
            now = datetime.now(timezone.utc)
            with Session(postgres) as db, db.begin():
                interview = db.get(Interview, interview_id)
                db.add(InterviewAudio(
                    id=audio_id, owner_id=interview.owner_id, interview_id=interview_id,
                    interview_question_id=UUID(question_id), object_key=object_key,
                    content_type="audio/webm", size_bytes=15, duration_ms=1200,
                    expires_at=now + timedelta(days=1), ready_at=now,
                ))
            response = await owner.put(f"interviews/{interview_id}/questions/{question_id}/answer",
                                       json={"mode": "audio", "audioId": str(audio_id)})
            assert response.status_code == 201, response.text
            return response.json()["id"], UUID(response.json()["transcriptionJobId"])

        answer_id, job_id = await submit_audio(question_ids[0], "interviews/original-1")
        status_url = f"answers/{answer_id}/transcription"
        transcript_url = f"answers/{answer_id}/transcript"
        assert (await other.get(status_url)).status_code == 404
        assert (await other.put(transcript_url, json={"text": "越权"})).status_code == 404
        assert (await owner.get(status_url)).json()["status"] == "pending"

        run_job(job_id, 1)
        failed = (await owner.get(status_url)).json()
        assert (failed["status"], failed["attempt"], failed["failure"]["code"]) == ("failed", 1, "ASR_TIMEOUT")
        assert (await owner.get(f"answers/{answer_id}")).json()["status"] == "transcription_failed"
        headers = {"Idempotency-Key": "retry-asr"}
        retried = await owner.post(f"{status_url}/retry", headers=headers)
        assert retried.status_code == 202, retried.text
        assert (retried.json()["id"], retried.json()["attempt"]) == (str(job_id), 2)
        assert (await owner.post(f"{status_url}/retry", headers=headers)).json() == retried.json()

        late_worker = asyncio.create_task(asyncio.to_thread(run_job, job_id, 2))
        try:
            assert await asyncio.to_thread(started.wait, 10)
            current = (await owner.get(f"answers/{answer_id}")).json()
            assert current["status"] == "transcribing"
            corrected = await owner.put(transcript_url, json={"text": "人工修正文字"})
            assert corrected.status_code == 200, corrected.text
        finally:
            allow_result.set()
            await late_worker
        latest = (await owner.get(f"answers/{answer_id}")).json()
        assert (latest["status"], latest["textSource"], latest["text"]) == ("ready", "corrected", "人工修正文字")
        assert (await owner.get(status_url)).json()["status"] == "cancelled"
        assert original_keys == ["interviews/original-1", "interviews/original-1"]
        with Session(postgres) as db:
            attempts = db.get(Job, job_id).payload["attempts"]
            assert attempts["1"]["failure"]["code"] == "ASR_TIMEOUT"
            assert attempts["2"]["status"] == "cancelled"
            events = list(db.scalars(select(Job).where(
                Job.kind == INTERVIEW_ADVANCE_KIND, Job.payload["interviewId"].as_string() == str(interview_id),
            )))
            assert len(events) == 4

        second_answer_id, second_job_id = await submit_audio(question_ids[1], "interviews/original-2")
        second_status_url = f"answers/{second_answer_id}/transcription"

        def decoder_io_failed(_path):
            raise OSError("temporary local audio file I/O")

        with monkeypatch.context() as failing:
            failing.setattr(asr, "transcribe_audio", decoder_io_failed)
            run_job(second_job_id, 1)
        assert (await owner.get(f"answers/{second_answer_id}")).json()["status"] == "transcription_failed"
        retried = await owner.post(f"{second_status_url}/retry", headers={"Idempotency-Key": "retry-io"})
        assert retried.status_code == 202 and retried.json()["attempt"] == 2

        original_complete = worker._complete
        completion_calls = 0

        def disconnect_on_commit(*args, **kwargs):
            nonlocal completion_calls
            completion_calls += 1
            if completion_calls == 1:
                raise OperationalError("UPDATE interview_answers", {}, ConnectionError("temporary database connection"))
            return original_complete(*args, **kwargs)

        with monkeypatch.context() as failing:
            failing.setattr(worker, "_complete", disconnect_on_commit)
            run_job(second_job_id, 2)
        assert (await owner.get(second_status_url)).json()["status"] == "failed"
        assert (await owner.get(f"answers/{second_answer_id}")).json()["status"] == "transcription_failed"
        retried = await owner.post(f"{second_status_url}/retry", headers={"Idempotency-Key": "retry-db-commit"})
        assert retried.status_code == 202 and retried.json()["attempt"] == 3

        def database_unavailable(*_args, **_kwargs):
            raise OperationalError("UPDATE interview_answers", {}, ConnectionError("database unavailable"))

        with monkeypatch.context() as failing:
            failing.setattr(worker, "_complete", database_unavailable)
            with pytest.raises(OperationalError):
                run_job(second_job_id, 3)
        recoverable = (await owner.get(second_status_url)).json()
        assert (recoverable["status"], recoverable["attempt"]) == ("running", 3)
        run_job(second_job_id, 3)
        result = (await owner.get(f"answers/{second_answer_id}")).json()
        assert (result["status"], result["textSource"], result["text"]) == ("ready", "asr", "独立语音识别成功")
        with Session(postgres) as db, db.begin():
            db.get(Interview, interview_id).status = "evaluating"
        frozen = await owner.put(transcript_url, json={"text": "冻结后编辑"})
        assert (frozen.status_code, frozen.json()["code"]) == (409, "EVALUATION_INPUT_LOCKED")
        frozen_retry = await owner.post(f"{status_url}/retry", headers={"Idempotency-Key": "retry-frozen"})
        assert (frozen_retry.status_code, frozen_retry.json()["code"]) == (409, "EVALUATION_INPUT_LOCKED")
