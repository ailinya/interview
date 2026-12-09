from datetime import datetime, timedelta, timezone
from hashlib import sha256
import logging
from pathlib import Path
from subprocess import TimeoutExpired, run
from tempfile import TemporaryDirectory
from typing import BinaryIO
from uuid import UUID, uuid4

from imageio_ffmpeg import get_ffmpeg_exe
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.core.errors import Problem, database_unavailable, resource_not_found
from app.infrastructure.storage import rustfs
from app.modules.interviews.models import Interview, InterviewAnswer, InterviewAudio, InterviewQuestionSnapshot
from app.modules.interviews.schemas import AudioRecording
from app.modules.jobs.service import worker_engine


MAX_AUDIO_BYTES = 20 * 1024 * 1024
MAX_AUDIO_DURATION_MS = 600_000
UNSUBMITTED_TTL = timedelta(hours=1)
FORMATS = {
    "audio/webm": ("matroska", "webm"),
    "audio/mp4": ("mov", "mp4"),
}
logger = logging.getLogger(__name__)


def _unsupported_audio() -> Problem:
    return Problem(415, "UNSUPPORTED_FILE_TYPE", "仅支持可播放的 WebM 或 MP4 录音")


def _audio_duration(path: Path, demuxer: str) -> int:
    command = [
        get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
        "-protocol_whitelist", "file", "-progress", "pipe:1", "-f", demuxer, "-i", str(path),
        "-map", "0:a:0", "-vn", "-t", str(MAX_AUDIO_DURATION_MS / 1000 + 1), "-f", "null", "-",
    ]
    try:
        result = run(command, capture_output=True, timeout=25, check=False)
    except TimeoutExpired:
        raise _unsupported_audio() from None
    except OSError:
        raise database_unavailable() from None
    duration_us = max(
        (int(value) for line in result.stdout.splitlines()
         if (value := line.removeprefix(b"out_time_us=")) != line and value.isdigit()),
        default=0,
    )
    if result.returncode != 0 or duration_us <= 0:
        raise _unsupported_audio()
    if duration_us > MAX_AUDIO_DURATION_MS * 1000:
        raise Problem(422, "VALIDATION_FAILED", "单题录音时长不能超过 10 分钟")
    return (duration_us + 999) // 1000


def _copy_upload(stream: BinaryIO, path: Path) -> tuple[int, str]:
    digest = sha256()
    size = 0
    with path.open("wb") as output:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_AUDIO_BYTES:
                raise Problem(413, "FILE_TOO_LARGE", "录音文件不能超过 20 MiB")
            digest.update(chunk)
            output.write(chunk)
    if size == 0:
        raise _unsupported_audio()
    return size, digest.hexdigest()


def _recording(row: InterviewAudio) -> AudioRecording:
    return AudioRecording(
        id=row.id, interview_id=row.interview_id, interview_question_id=row.interview_question_id,
        media_type=row.content_type, size_bytes=row.size_bytes, expires_at=row.expires_at,
    )


def _upload_target(
    db: Session, owner_id: UUID, interview_id: UUID, question_id: UUID, *, lock: bool = False,
) -> Interview:
    statement = select(Interview).join(
        InterviewQuestionSnapshot, InterviewQuestionSnapshot.interview_id == Interview.id,
    ).where(
        Interview.id == interview_id, Interview.owner_id == owner_id, InterviewQuestionSnapshot.id == question_id,
    )
    if lock:
        statement = statement.with_for_update(of=Interview).execution_options(populate_existing=True)
    target = db.scalar(statement)
    if target is None:
        raise Problem(404, "RELATED_RESOURCE_NOT_FOUND", "关联资源不存在或当前账号不可见")
    return target


def upload_audio(
    db: Session, owner_id: UUID, interview_id: UUID, question_id: UUID,
    key: str, stream: BinaryIO, content_type: str | None,
) -> AudioRecording:
    _upload_target(db, owner_id, interview_id, question_id)
    media_type = (content_type or "").partition(";")[0].strip().lower()
    container = FORMATS.get(media_type)
    if container is None:
        raise _unsupported_audio()
    demuxer, extension = container
    with TemporaryDirectory(prefix="zhiyu-interview-audio-") as directory:
        path = Path(directory) / f"recording.{extension}"
        size, digest = _copy_upload(stream, path)
        operation = "uploadAnswerAudio"
        fingerprint = request_fingerprint({
            "interviewId": str(interview_id), "interviewQuestionId": str(question_id),
            "mediaType": media_type, "sha256": digest,
        })
        replay = find_replay(db, owner_id, operation, "", key, fingerprint)
        if replay is None:
            duration_ms = _audio_duration(path, demuxer)
            target = _upload_target(db, owner_id, interview_id, question_id, lock=True)
            answered = db.scalar(select(InterviewAnswer.id).where(
                InterviewAnswer.interview_id == interview_id, InterviewAnswer.interview_question_id == question_id,
            ))
            if target.status != "in_progress" or target.finish_requested_at is not None or answered is not None:
                raise Problem(409, "INVALID_STATE", "当前题目无法上传录音")
            audio_id = uuid4()
            db.add(InterviewAudio(
                id=audio_id, owner_id=owner_id, interview_id=interview_id, interview_question_id=question_id,
                object_key=f"interview-audio/{owner_id}/{audio_id}", content_type=media_type, size_bytes=size,
                duration_ms=duration_ms, expires_at=datetime.now(timezone.utc) + UNSUBMITTED_TTL,
            ))
            # Reserve the row before putting the object so interrupted writes remain eligible for cleanup.
            save_replay(db, owner_id, operation, "", key, fingerprint, {"id": str(audio_id)})
            db.commit()
        else:
            audio_id = UUID(replay["id"])

        row = db.scalar(select(InterviewAudio).where(
            InterviewAudio.id == audio_id, InterviewAudio.owner_id == owner_id,
        ).with_for_update())
        now = datetime.now(timezone.utc)
        if row is None or (row.expires_at is not None and row.expires_at <= now):
            code = "AUDIO_UPLOAD_EXPIRED" if replay is not None else "INVALID_STATE"
            raise Problem(409, code, "录音上传已过期，请重新上传")
        if row.ready_at is None:
            try:
                with path.open("rb") as body:
                    rustfs.store_object(row.object_key, body, size, media_type)
            except rustfs.StorageUnavailable:
                raise database_unavailable() from None
            row.ready_at = datetime.now(timezone.utc)
        result = _recording(row)
        db.commit()
        return result


def _owned_audio(db: Session, owner_id: UUID, audio_id: UUID) -> InterviewAudio:
    row = db.scalar(select(InterviewAudio).where(
        InterviewAudio.id == audio_id, InterviewAudio.owner_id == owner_id, InterviewAudio.ready_at.is_not(None),
        or_(InterviewAudio.submitted_at.is_not(None), InterviewAudio.expires_at > datetime.now(timezone.utc)),
    ))
    if row is None:
        raise resource_not_found()
    return row


def get_audio(db: Session, owner_id: UUID, audio_id: UUID) -> AudioRecording:
    return _recording(_owned_audio(db, owner_id, audio_id))


def audio_content_url(db: Session, owner_id: UUID, audio_id: UUID) -> str:
    row = _owned_audio(db, owner_id, audio_id)
    extension = FORMATS[row.content_type][1]
    try:
        return rustfs.sign_get(row.object_key, f"回答录音.{extension}", row.content_type, "inline")
    except rustfs.StorageUnavailable:
        raise database_unavailable() from None


def bind_audio(
    db: Session, owner_id: UUID, interview_id: UUID, question_id: UUID, audio_id: UUID, now: datetime,
) -> None:
    row = db.scalar(select(InterviewAudio).where(
        InterviewAudio.id == audio_id, InterviewAudio.owner_id == owner_id,
        InterviewAudio.interview_id == interview_id, InterviewAudio.interview_question_id == question_id,
        InterviewAudio.ready_at.is_not(None),
    ).with_for_update())
    if row is None:
        raise Problem(404, "RELATED_RESOURCE_NOT_FOUND", "关联资源不存在或当前账号不可见")
    if row.submitted_at is not None or row.expires_at is None or row.expires_at <= datetime.now(timezone.utc):
        raise Problem(409, "AUDIO_BINDING_CONFLICT", "录音已被使用或已过期")
    row.submitted_at = now
    row.expires_at = None


def expire_unsubmitted_audio(limit: int = 50) -> int:
    engine = worker_engine()
    cutoff = datetime.now(timezone.utc)
    eligible = (InterviewAudio.submitted_at.is_(None), InterviewAudio.expires_at <= cutoff)
    with Session(engine) as db:
        ids = list(db.scalars(
            select(InterviewAudio.id).where(*eligible).order_by(InterviewAudio.expires_at, InterviewAudio.id).limit(limit)
        ))
    count = 0
    for audio_id in ids:
        with Session(engine) as db, db.begin():
            row = db.scalar(select(InterviewAudio).where(
                InterviewAudio.id == audio_id, *eligible,
            ).with_for_update(skip_locked=True))
            if row is None:
                continue
            try:
                rustfs.remove_object(row.object_key)
            except rustfs.StorageUnavailable:
                logger.warning("interview_audio_cleanup_deferred audio_id=%s", row.id)
                continue
            db.delete(row)
            count += 1
    return count
