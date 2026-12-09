"""P3 面试场次、作答、录音、转写和评审接口。"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Path, Query, Response
from fastapi.responses import RedirectResponse

from app.api.dependencies import CurrentUser, Database
from app.api.idempotency import IdempotencyKey
from app.api.pagination import Cursor, Page, PageLimit
from app.api.v1.knowledge_bases import origin_required, prevent_private_cache
from app.modules.interviews import audio, service
from app.modules.interviews.schemas import (
    AnswerCreate, AudioRecording, AudioUpload, InterviewAnswer, InterviewCreate, InterviewDetail,
    InterviewStatus, InterviewSummary,
)


router = APIRouter(tags=["面试与报告"], dependencies=[Depends(prevent_private_cache)])
InterviewId = Annotated[UUID, Path(alias="interviewId")]
InterviewQuestionId = Annotated[UUID, Path(alias="interviewQuestionId")]
AnswerId = Annotated[UUID, Path(alias="answerId")]
AudioId = Annotated[UUID, Path(alias="audioId")]
QuestionSetFilter = Annotated[UUID | None, Query(alias="questionSetId")]


@router.post(
    "/interviews", status_code=201, response_model=InterviewDetail,
    operation_id="createInterview", dependencies=origin_required,
)
def create_interview(
    payload: InterviewCreate, response: Response, db: Database, user: CurrentUser, key: IdempotencyKey,
):
    interview = service.create_interview(db, user.id, payload, key)
    response.headers["Location"] = f"/api/v1/interviews/{interview.id}"
    return interview


@router.get("/interviews", response_model=Page[InterviewSummary], operation_id="listInterviews")
def list_interviews(
    db: Database, user: CurrentUser, cursor: Cursor = None, limit: PageLimit = 20,
    status: InterviewStatus | None = None, question_set_id: QuestionSetFilter = None,
):
    return service.list_interviews(db, user.id, cursor, limit, status, question_set_id)


@router.get("/interviews/{interviewId}", response_model=InterviewDetail, operation_id="getInterview")
def get_interview(interview_id: InterviewId, db: Database, user: CurrentUser):
    return service.get_interview(db, user.id, interview_id)


@router.post(
    "/interviews/{interviewId}/finish", status_code=202, response_model=InterviewDetail,
    operation_id="finishInterview", dependencies=origin_required,
    responses={200: {"model": InterviewDetail, "description": "返回评审后的场次"}},
)
def finish_interview(interview_id: InterviewId, response: Response, db: Database, user: CurrentUser):
    status, interview = service.finish_interview(db, user.id, interview_id)
    response.status_code = status
    if status == 202:
        response.headers["Location"] = f"/api/v1/interviews/{interview.id}"
    return interview


@router.put(
    "/interviews/{interviewId}/questions/{interviewQuestionId}/answer", status_code=201,
    response_model=InterviewAnswer, operation_id="submitInterviewAnswer", dependencies=origin_required,
    responses={200: {"model": InterviewAnswer, "description": "重放相同回答"}},
)
def submit_interview_answer(
    interview_id: InterviewId, interview_question_id: InterviewQuestionId, payload: AnswerCreate,
    response: Response, db: Database, user: CurrentUser,
):
    status, answer = service.submit_answer(db, user.id, interview_id, interview_question_id, payload)
    response.status_code = status
    if status == 201:
        response.headers["Location"] = f"/api/v1/answers/{answer.id}"
    return answer


@router.get("/answers/{answerId}", response_model=InterviewAnswer, operation_id="getInterviewAnswer")
def get_interview_answer(answer_id: AnswerId, db: Database, user: CurrentUser):
    return service.get_answer(db, user.id, answer_id)


@router.post(
    "/audio", status_code=201, response_model=AudioRecording,
    operation_id="uploadAnswerAudio", dependencies=origin_required,
)
def upload_answer_audio(
    payload: Annotated[AudioUpload, Form(media_type="multipart/form-data")],
    response: Response, db: Database, user: CurrentUser, key: IdempotencyKey,
):
    recording = audio.upload_audio(
        db, user.id, payload.interview_id, payload.interview_question_id,
        key, payload.file.file, payload.file.content_type,
    )
    response.headers["Location"] = f"/api/v1/audio/{recording.id}"
    return recording


@router.get("/audio/{audioId}", response_model=AudioRecording, operation_id="getAnswerAudio")
def get_answer_audio(audio_id: AudioId, db: Database, user: CurrentUser):
    return audio.get_audio(db, user.id, audio_id)


@router.get(
    "/audio/{audioId}/content", status_code=303, response_class=RedirectResponse,
    operation_id="openAnswerAudio",
)
def open_answer_audio(audio_id: AudioId, db: Database, user: CurrentUser):
    return RedirectResponse(
        audio.audio_content_url(db, user.id, audio_id), status_code=303,
        headers={"Cache-Control": "private, no-store"},
    )
