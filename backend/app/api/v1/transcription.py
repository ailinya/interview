from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Response

from app.api.dependencies import CurrentUser, Database
from app.api.idempotency import IdempotencyKey
from app.api.v1.knowledge_bases import origin_required, prevent_private_cache
from app.modules.interviews import transcription
from app.modules.interviews.schemas import InterviewAnswer
from app.modules.interviews.transcription import TranscriptCorrection, TranscriptionJob


router = APIRouter(tags=["面试与报告"], dependencies=[Depends(prevent_private_cache)])
AnswerId = Annotated[UUID, Path(alias="answerId")]


@router.get(
    "/answers/{answerId}/transcription", response_model=TranscriptionJob, operation_id="getAnswerTranscription",
)
def get_answer_transcription(answer_id: AnswerId, user: CurrentUser, db: Database):
    return transcription.get_transcription(db, user.id, answer_id)


@router.post(
    "/answers/{answerId}/transcription/retry", response_model=TranscriptionJob, status_code=202,
    operation_id="retryAnswerTranscription", dependencies=origin_required,
)
def retry_answer_transcription(answer_id: AnswerId, response: Response, user: CurrentUser, db: Database, key: IdempotencyKey):
    result = transcription.retry_transcription(db, user.id, answer_id, key)
    response.headers["Location"] = f"/api/v1/answers/{answer_id}/transcription"
    return result


@router.put(
    "/answers/{answerId}/transcript", response_model=InterviewAnswer,
    operation_id="correctAnswerTranscript", dependencies=origin_required,
)
def correct_answer_transcript(answer_id: AnswerId, payload: TranscriptCorrection, user: CurrentUser, db: Database):
    return transcription.correct_transcript(db, user.id, answer_id, payload.text)
