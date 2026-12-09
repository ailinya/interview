from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.models import asr
from app.core.errors import Problem
from app.infrastructure.storage import rustfs
from app.modules.interviews import transcription
from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, dispatch_job, worker_engine


def _active_attempt(db, job_id, attempt, owner_id, answer_id):
    interview, answer = transcription._get_answer(db, owner_id, answer_id, lock=True)
    if answer.transcription_job_id != job_id or answer.text_source == "corrected":
        return None
    job = transcription._get_job(db, interview, answer, lock=True)
    if job.attempt != attempt or job.status != "running" or interview.status in transcription.FROZEN_STATES:
        return None
    return interview, answer, job


def _complete(engine, job_id, attempt, owner_id, answer_id, text, failure) -> bool:
    from app.modules.interviews.service import prepare_evaluation

    with Session(engine) as db, db.begin():
        active = _active_attempt(db, job_id, attempt, owner_id, answer_id)
        if active is None:
            return False
        interview, answer, job = active
        now = datetime.now(timezone.utc)
        answer.updated_at = interview.updated_at = now
        job.finished_at = now
        job.failure = answer.failure = failure
        if failure:
            answer.status, job.status = "transcription_failed", "failed"
            job.stage = "transcription_failed"
        else:
            answer.text, answer.text_source, answer.status = text, "asr", "ready"
            job.status, job.stage, job.progress = "succeeded", "transcribed", 100
        transcription.record_attempt(job, job.status, now, failure)
        evaluation_id = prepare_evaluation(db, interview) if failure is None else None
        advance_id = transcription.enqueue_transcript_advance(db, interview)
    dispatch_job(advance_id)
    if evaluation_id is not None:
        dispatch_job(evaluation_id)
    return True


def finalize_transcription_failure(job_id: UUID, attempt: int, failure: dict) -> bool:
    engine = worker_engine()
    with Session(engine) as db:
        job = db.get(Job, job_id)
        if (job is None or job.kind != transcription.TRANSCRIPTION_KIND
                or job.attempt != attempt or job.status != "running"):
            return False
        owner_id = job.owner_id
        answer_id = UUID(job.payload["answerId"])
    try:
        return _complete(engine, job_id, attempt, owner_id, answer_id, None, failure)
    except Problem as error:
        if error.status != 404:
            raise
        return False


def process_transcription_job(job_id: UUID, attempt: int) -> None:
    from app.modules.interviews.models import InterviewAudio

    engine = worker_engine()
    with Session(engine) as db:
        job = db.get(Job, job_id)
        if (job is None or job.kind != transcription.TRANSCRIPTION_KIND
                or job.attempt != attempt or job.status != "running"):
            return
        owner_id = job.owner_id
        answer_id = UUID(job.payload["answerId"])

    text, failure = None, None
    try:
        with Session(engine) as db, db.begin():
            active = _active_attempt(db, job_id, attempt, owner_id, answer_id)
            if active is None:
                return
            interview, answer, job = active
            audio = db.get(InterviewAudio, answer.audio_id)
            if (audio is None or audio.owner_id != owner_id or audio.interview_id != interview.id
                    or audio.interview_question_id != answer.interview_question_id or audio.submitted_at is None
                    or job.payload["audioId"] != str(audio.id)):
                raise JobError("ASR_AUDIO_NOT_FOUND", "原始录音不存在或不可访问", retryable=False)
            object_key = audio.object_key
            suffix = ".webm" if audio.content_type.split(";", maxsplit=1)[0] == "audio/webm" else ".mp4"
            now = datetime.now(timezone.utc)
            answer.status = "transcribing"
            answer.updated_at = now
            job.stage, job.progress = "transcribing", 30
            transcription.record_attempt(job, "running", now)
        with TemporaryDirectory(prefix="zhiyu-interview-asr-") as temp:
            recording = Path(temp) / f"answer{suffix}"
            rustfs.download_object(object_key, recording)
            text = asr.transcribe_audio(recording)
    except JobError as error:
        failure = error.failure
    except (rustfs.StorageUnavailable, OSError):
        failure = JobError("ASR_AUDIO_UNAVAILABLE", "暂时无法读取原始录音，请重试").failure
    except Problem as error:
        if error.status == 404:
            raise JobError("RELATED_RESOURCE_NOT_FOUND", "录音回答不存在或不可访问", retryable=False) from None
        raise
    _complete(engine, job_id, attempt, owner_id, answer_id, text, failure)
