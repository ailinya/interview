from datetime import datetime, timedelta, timezone
from subprocess import run
from uuid import UUID, uuid4

from imageio_ffmpeg import get_ffmpeg_exe
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.interviews import audio, service
from app.modules.interviews.models import INTERVIEW_ADVANCE_KIND, Interview, InterviewAudio, InterviewQuestionSnapshot
from app.modules.interviews.transcription import TRANSCRIPTION_KIND
from app.modules.jobs.models import Job, JobDispatch

from test_p0_postgresql import anyio_backend, browser, login, postgres, register  # noqa: F401


@pytest.fixture
def sample_audio(tmp_path):
    path = tmp_path / "answer.webm"
    run([
        get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=420",
        "-t", "0.4", "-c:a", "libopus", "-f", "webm", str(path),
    ], check=True, timeout=10)
    return path.read_bytes()


def _seed_interview(engine, owner_id):
    interview_id = uuid4()
    question_ids = [uuid4(), uuid4()]
    with Session(engine) as db, db.begin():
        db.add(Interview(id=interview_id, owner_id=owner_id, title="录音作答", question_count=2))
        db.flush()
        db.add_all(
            InterviewQuestionSnapshot(
                id=question_id, interview_id=interview_id, source_question_id=uuid4(), position=position,
                content={"prompt": f"题目 {position}", "questionType": "原理题", "difficulty": "medium"},
            )
            for position, question_id in enumerate(question_ids, 1)
        )
    return interview_id, question_ids


async def _account(client, username):
    assert (await register(client, username)).status_code == 201
    response = await login(client, username)
    assert response.status_code == 200
    return UUID(response.json()["user"]["id"])


@pytest.mark.anyio
async def test_audio_upload_retry_binding_and_expiry(postgres, monkeypatch, sample_audio):
    objects = {}
    writes = []
    dispatched = []

    def store_object(key, body, size, media_type):
        writes.append(key)
        objects[key] = body.read()
        assert len(objects[key]) == size and media_type == "audio/webm"
        if len(writes) == 1:
            raise audio.rustfs.StorageUnavailable("lost upload acknowledgement")

    def dispatch(job_id):
        with Session(postgres) as db:
            job = db.get(Job, job_id)
            assert db.get(JobDispatch, (job_id, 1)) is not None
            dispatched.append(job.kind)

    monkeypatch.setattr(audio.rustfs, "store_object", store_object)
    monkeypatch.setattr(audio.rustfs, "remove_object", lambda key: objects.pop(key, None))
    monkeypatch.setattr(audio.rustfs, "sign_get", lambda key, *args: f"https://storage.test/{key}?signed=yes")
    monkeypatch.setattr(service, "dispatch_job", dispatch)

    async with browser() as owner, browser() as other, browser() as anonymous:
        owner_id = await _account(owner, "audioowner")
        await _account(other, "audioother")
        interview_id, (first, second) = _seed_interview(postgres, owner_id)

        async def upload(client, key, question=first, content=sample_audio, media_type="audio/webm;codecs=opus"):
            return await client.post(
                "audio", headers={"Idempotency-Key": key},
                data={"interviewId": str(interview_id), "interviewQuestionId": str(question)},
                files={"file": ("answer.dat", content, media_type)},
            )

        assert (await upload(anonymous, "unauthed")).status_code == 401
        assert (await upload(other, "foreign")).status_code == 404
        assert (await upload(owner, "missing-question", question=uuid4())).status_code == 404
        assert (await upload(owner, "unsupported", media_type="text/plain")).status_code == 415
        assert (await upload(owner, "unreadable", content=b"Not encoded audio")).status_code == 415
        with monkeypatch.context() as limits:
            limits.setattr(audio, "MAX_AUDIO_BYTES", 100)
            assert (await upload(owner, "size")).status_code == 413
        with monkeypatch.context() as limits:
            limits.setattr(audio, "MAX_AUDIO_DURATION_MS", 100)
            assert (await upload(owner, "duration")).status_code == 422

        failed = await upload(owner, "recoverable")
        assert failed.status_code == 503
        with Session(postgres) as db:
            reserved = db.scalar(select(InterviewAudio).where(InterviewAudio.owner_id == owner_id))
            assert reserved.ready_at is None
            reserved_id = reserved.id
        assert (await owner.get(f"audio/{reserved_id}")).status_code == 404
        uploaded = await upload(owner, "recoverable")
        assert uploaded.status_code == 201, uploaded.text
        metadata = uploaded.json()
        audio_id = metadata["id"]
        assert audio_id == str(reserved_id) and writes[0] == writes[1]
        assert metadata["expiresAt"] is not None and metadata["mediaType"] == "audio/webm"
        assert metadata["sizeBytes"] == len(sample_audio)
        assert uploaded.headers["Location"] == f"/api/v1/audio/{audio_id}"
        assert (await upload(owner, "recoverable")).json() == metadata and len(writes) == 2
        conflict = await upload(owner, "recoverable", content=sample_audio + b"x")
        assert conflict.status_code == 409 and conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"

        assert (await other.get(f"audio/{audio_id}")).status_code == 404
        assert (await other.get(f"audio/{audio_id}/content")).status_code == 404
        playback = await owner.get(f"audio/{audio_id}/content")
        assert playback.status_code == 303
        assert playback.headers["location"].endswith(f"/{audio_id}?signed=yes")
        assert "no-store" in playback.headers["cache-control"]

        expired = await upload(owner, "expired", question=second)
        assert expired.status_code == 201, expired.text
        expired_id = expired.json()["id"]
        with Session(postgres) as db, db.begin():
            row = db.get(InterviewAudio, UUID(expired_id))
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            expired_object = row.object_key
        assert (await owner.get(f"audio/{expired_id}")).status_code == 404
        assert (await owner.get(f"audio/{expired_id}/content")).status_code == 404
        expired_replay = await upload(owner, "expired", question=second)
        assert expired_replay.status_code == 409 and expired_replay.json()["code"] == "AUDIO_UPLOAD_EXPIRED"

        async def bind(question, recording_id):
            return await owner.put(
                f"interviews/{interview_id}/questions/{question}/answer",
                json={"mode": "audio", "audioId": recording_id},
            )

        wrong_question = await bind(second, audio_id)
        assert wrong_question.status_code == 404 and wrong_question.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
        stale = await bind(second, expired_id)
        assert stale.status_code == 409 and stale.json()["code"] == "AUDIO_BINDING_CONFLICT"

        bound = await bind(first, audio_id)
        assert bound.status_code == 201, bound.text
        answer = bound.json()
        assert answer["status"] == "transcription_pending" and answer["audioId"] == audio_id
        assert answer["transcriptionJobId"] is not None and answer["text"] is None
        replay = await bind(first, audio_id)
        assert replay.status_code == 200 and replay.json() == answer
        assert dispatched == [INTERVIEW_ADVANCE_KIND, TRANSCRIPTION_KIND]
        assert (await owner.get(f"audio/{audio_id}")).json()["expiresAt"] is None
        assert audio.expire_unsubmitted_audio() == 1 and expired_object not in objects
        assert list(objects) == [writes[0]]

        cleaned_replay = await upload(owner, "expired", question=second)
        assert cleaned_replay.status_code == 409 and cleaned_replay.json()["code"] == "AUDIO_UPLOAD_EXPIRED"
        new_upload = await upload(owner, "new-recording-attempt", question=second)
        assert new_upload.status_code == 201 and new_upload.json()["id"] != expired_id
        assert (await bind(second, new_upload.json()["id"])).status_code == 201
        completed_question = await upload(owner, "completed-question", question=first)
        assert completed_question.status_code == 409 and completed_question.json()["code"] == "INVALID_STATE"


@pytest.mark.anyio
async def test_expiry_cleanup_skips_recording_locked_for_binding(postgres, monkeypatch, sample_audio):
    monkeypatch.setattr(audio.rustfs, "store_object", lambda *_args: None)
    deletions = []
    monkeypatch.setattr(audio.rustfs, "remove_object", deletions.append)
    async with browser() as owner:
        owner_id = await _account(owner, "audiocleanup")
        interview_id, (question_id, _) = _seed_interview(postgres, owner_id)
        result = await owner.post(
            "audio", headers={"Idempotency-Key": "in-flight"},
            data={"interviewId": str(interview_id), "interviewQuestionId": str(question_id)},
            files={"file": ("answer.webm", sample_audio, "audio/webm")},
        )
        assert result.status_code == 201, result.text
        audio_id = UUID(result.json()["id"])
        before_cutoff = datetime.now(timezone.utc)

        class CleanupDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return before_cutoff.astimezone(tz) + timedelta(hours=2)

        with Session(postgres) as db, db.begin():
            audio.bind_audio(db, owner_id, interview_id, question_id, audio_id, before_cutoff)
            db.flush()
            with monkeypatch.context() as clock:
                clock.setattr(audio, "datetime", CleanupDatetime)
                assert audio.expire_unsubmitted_audio() == 0
                assert deletions == []
        with Session(postgres) as db:
            bound = db.get(InterviewAudio, audio_id)
            assert bound.submitted_at == before_cutoff and bound.expires_at is None
