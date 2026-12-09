from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.api.pagination import paginate
from app.core.errors import Problem, resource_not_found
from app.modules.auth.models import User
from app.modules.interviews.audio import bind_audio
from app.modules.interviews.models import (
    EVALUATION_KIND, INTERVIEW_ADVANCE_KIND, Interview, InterviewAnswer, InterviewEvaluation, InterviewQuestionSnapshot,
)
from app.modules.interviews.schemas import (
    AnswerCreate, AudioAnswer, FromGeneration, FromSet, InterviewAnswer as AnswerResponse, InterviewCreate,
    InterviewDetail, InterviewQuestion, InterviewStatus, InterviewSummary,
)
from app.modules.jobs.service import dispatch_job, enqueue
from app.modules.question_generation import service as generation_service
from app.modules.question_generation.schemas import Question, TopicSource
from app.modules.saved_questions import service as saved_questions_service


def _related_not_found() -> Problem:
    return Problem(404, "RELATED_RESOURCE_NOT_FOUND", "关联资源不存在或当前账号不可见")


def _resolve_questions(
    db: Session, owner_id: UUID, payload: InterviewCreate,
) -> tuple[str, list[Question]]:
    if isinstance(payload, FromSet):
        question_set = saved_questions_service.get_question_set(db, owner_id, payload.question_set_id)
        return question_set.name, question_set.questions

    if isinstance(payload, FromGeneration):
        generation = generation_service.get_generation(db, owner_id, payload.generation_id)
        if generation.status != "succeeded" or not generation.questions:
            raise Problem(409, "INVALID_STATE", "出题任务尚未生成可用题目")
        questions = generation.questions
        if payload.question_ids:
            available = {question.id: question for question in questions}
            if any(question_id not in available for question_id in payload.question_ids):
                raise _related_not_found()
            questions = [available[question_id] for question_id in payload.question_ids]
        source = questions[0].source
        return source.topic.strip()[:120].rstrip() if isinstance(source, TopicSource) else "模拟面试", questions

    return "模拟面试", saved_questions_service.get_saved_questions_for_scope(db, owner_id, payload.question_ids)


def _summary(interview: Interview, answered_count: int) -> InterviewSummary:
    return InterviewSummary(
        id=interview.id, title=interview.title, question_set_id=interview.question_set_id,
        status=interview.status, question_count=interview.question_count, answered_count=answered_count,
        created_at=interview.created_at, updated_at=interview.updated_at,
    )


def _detail(
    interview: Interview, snapshots: list[InterviewQuestionSnapshot], answers: list[InterviewAnswer],
    evaluation_id: UUID | None = None,
) -> InterviewDetail:
    questions = [
        InterviewQuestion(
            id=snapshot.id, source_question_id=snapshot.source_question_id, position=snapshot.position,
            prompt=snapshot.content["prompt"], question_type=snapshot.content["questionType"],
            difficulty=snapshot.content["difficulty"],
        )
        for snapshot in snapshots
    ]
    answered_ids = {answer.interview_question_id for answer in answers}
    current_question_id = next((question.id for question in questions if question.id not in answered_ids), None)
    summary = _summary(interview, len(answers))
    return InterviewDetail(
        **summary.model_dump(), current_question_id=current_question_id, questions=questions,
        answers=[AnswerResponse.model_validate(answer) for answer in answers],
        finish_requested_at=interview.finish_requested_at, evaluation_id=evaluation_id,
    )


def _enqueue_advance(db: Session, interview: Interview) -> UUID:
    event = enqueue(
        db, owner_id=interview.owner_id, kind=INTERVIEW_ADVANCE_KIND,
        payload={"interviewId": str(interview.id)}, stage="queued",
    )
    return event.id


def create_interview(db: Session, owner_id: UUID, payload: InterviewCreate, key: str) -> InterviewDetail:
    operation = "createInterview"
    fingerprint = request_fingerprint(payload.model_dump(mode="json", by_alias=True, exclude_unset=True))
    replay = find_replay(db, owner_id, operation, "", key, fingerprint)
    if replay is not None:
        return InterviewDetail.model_validate(replay)

    # Coordinate with saved-question and set edits so the snapshot reads one selection.
    if not isinstance(payload, FromGeneration):
        db.execute(select(User.id).where(User.id == owner_id).with_for_update()).scalar_one()
    try:
        title, questions = _resolve_questions(db, owner_id, payload)
    except Problem as error:
        if error.status == 404:
            raise _related_not_found() from None
        raise
    if not questions:
        raise Problem(409, "INVALID_STATE", "所选来源没有可用题目")
    interview = Interview(
        owner_id=owner_id, title=title, question_count=len(questions),
        question_set_id=payload.question_set_id if isinstance(payload, FromSet) else None,
        generation_id=payload.generation_id if isinstance(payload, FromGeneration) else None,
    )
    db.add(interview)
    db.flush()
    snapshots = [
        InterviewQuestionSnapshot(
            interview_id=interview.id, source_question_id=question.id, position=position,
            content=question.model_dump(mode="json", by_alias=True),
        )
        for position, question in enumerate(questions, 1)
    ]
    db.add_all(snapshots)
    db.flush()
    result = _detail(interview, snapshots, [])
    event_id = _enqueue_advance(db, interview)
    save_replay(db, owner_id, operation, "", key, fingerprint, result.model_dump(mode="json"))
    db.commit()
    dispatch_job(event_id)
    return result


def _owned_interview(
    db: Session, owner_id: UUID, interview_id: UUID, *, lock: bool = False,
) -> Interview:
    query = select(Interview).where(Interview.id == interview_id, Interview.owner_id == owner_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    interview = db.scalar(query)
    if interview is None:
        raise resource_not_found()
    return interview


def get_interview(db: Session, owner_id: UUID, interview_id: UUID) -> InterviewDetail:
    return _read_detail(db, _owned_interview(db, owner_id, interview_id))


def _read_detail(db: Session, interview: Interview) -> InterviewDetail:
    snapshots = list(db.scalars(
        select(InterviewQuestionSnapshot).where(InterviewQuestionSnapshot.interview_id == interview.id)
        .order_by(InterviewQuestionSnapshot.position)
    ))
    answers = list(db.scalars(
        select(InterviewAnswer).join(
            InterviewQuestionSnapshot, InterviewQuestionSnapshot.id == InterviewAnswer.interview_question_id,
        ).where(InterviewAnswer.interview_id == interview.id).order_by(InterviewQuestionSnapshot.position)
    ))
    evaluation_id = db.scalar(select(InterviewEvaluation.id).where(InterviewEvaluation.interview_id == interview.id))
    return _detail(interview, snapshots, answers, evaluation_id)


def prepare_evaluation(db: Session, interview: Interview) -> UUID | None:
    """Freeze the ordered answers once ready, with the interview row locked by the caller."""
    if interview.finish_requested_at is None or interview.status not in {"in_progress", "awaiting_transcripts"}:
        return None

    db.flush()
    submissions = db.execute(
        select(InterviewQuestionSnapshot, InterviewAnswer).join(
            InterviewAnswer, InterviewAnswer.interview_question_id == InterviewQuestionSnapshot.id,
        ).where(
            InterviewQuestionSnapshot.interview_id == interview.id,
        ).order_by(InterviewQuestionSnapshot.position)
    ).all()
    if len(submissions) != interview.question_count or any(
        answer.status != "ready" or not (answer.text or "").strip() for _, answer in submissions
    ):
        interview.status = "awaiting_transcripts"
        return None

    questions = [
        {
            "interviewQuestionId": str(question.id),
            "prompt": question.content["prompt"],
            "questionType": question.content["questionType"],
            "difficulty": question.content["difficulty"],
            "referenceAnswer": question.content["referenceAnswer"],
            "gradingCriteria": question.content["gradingCriteria"],
            "knowledgePoints": question.content["knowledgePoints"],
            "source": question.content.get("source"),
            "citations": question.content.get("citations", []),
            "answerId": str(answer.id),
            "answerUpdatedAt": answer.updated_at.isoformat(),
            "text": answer.text,
            "textSource": answer.text_source,
        }
        for question, answer in submissions
    ]
    job = enqueue(
        db, owner_id=interview.owner_id, kind=EVALUATION_KIND,
        payload={"interviewId": str(interview.id)}, stage="queued",
    )
    db.add(InterviewEvaluation(id=job.id, interview_id=interview.id, frozen_input={"questions": questions}))
    interview.status = "evaluating"
    return job.id


def finish_interview(db: Session, owner_id: UUID, interview_id: UUID) -> tuple[int, InterviewDetail]:
    interview = _owned_interview(db, owner_id, interview_id, lock=True)
    first_request = interview.finish_requested_at is None
    if first_request:
        submitted_count = db.scalar(select(func.count()).select_from(InterviewAnswer).where(
            InterviewAnswer.interview_id == interview.id,
        ))
        if submitted_count != interview.question_count:
            raise Problem(409, "ANSWERS_MISSING", "尚有未提交的题目")
        interview.finish_requested_at = datetime.now(timezone.utc)

    evaluation_id = prepare_evaluation(db, interview)
    event_id = _enqueue_advance(db, interview) if first_request or evaluation_id is not None else None
    db.flush()
    result = _read_detail(db, interview)
    db.commit()
    if event_id is not None:
        dispatch_job(event_id)
    if evaluation_id is not None:
        dispatch_job(evaluation_id)
    status = 200 if result.status in {"completed", "evaluation_failed"} else 202
    return status, result


def list_interviews(
    db: Session, owner_id: UUID, cursor: str | None, limit: int,
    status: InterviewStatus | None, question_set_id: UUID | None,
) -> dict:
    query = select(Interview).where(Interview.owner_id == owner_id)
    if status is not None:
        query = query.where(Interview.status == status)
    if question_set_id is not None:
        query = query.where(Interview.question_set_id == question_set_id)
    page = paginate(
        db, query, Interview, Interview.created_at, limit=limit, cursor=cursor,
        scope=("interviews", owner_id, status, question_set_id), descending=True,
    )
    interviews = page["items"]
    if interviews:
        counts = dict(db.execute(
            select(InterviewAnswer.interview_id, func.count()).where(
                InterviewAnswer.interview_id.in_([interview.id for interview in interviews]),
            ).group_by(InterviewAnswer.interview_id)
        ).all())
        page["items"] = [_summary(interview, counts.get(interview.id, 0)) for interview in interviews]
    return page


def get_answer(db: Session, owner_id: UUID, answer_id: UUID) -> AnswerResponse:
    answer = db.scalar(
        select(InterviewAnswer).join(Interview, Interview.id == InterviewAnswer.interview_id)
        .where(InterviewAnswer.id == answer_id, Interview.owner_id == owner_id)
    )
    if answer is None:
        raise resource_not_found()
    return AnswerResponse.model_validate(answer)


def submit_answer(
    db: Session, owner_id: UUID, interview_id: UUID, question_id: UUID, payload: AnswerCreate,
) -> tuple[int, AnswerResponse]:
    interview = _owned_interview(db, owner_id, interview_id, lock=True)
    question = db.get(InterviewQuestionSnapshot, question_id)
    if question is None or question.interview_id != interview.id:
        raise resource_not_found()

    existing = db.scalar(select(InterviewAnswer).where(
        InterviewAnswer.interview_id == interview.id, InterviewAnswer.interview_question_id == question.id,
    ))
    if existing is not None:
        same_response = existing.mode == payload.mode and (
            existing.audio_id == payload.audio_id if isinstance(payload, AudioAnswer) else existing.text == payload.text
        )
        if same_response:
            return 200, AnswerResponse.model_validate(existing)
        raise Problem(409, "ANSWER_ALREADY_SUBMITTED", "该题已存在不同的已提交回答")

    if interview.status != "in_progress" or interview.finish_requested_at is not None:
        raise Problem(409, "INVALID_STATE", "当前场次无法提交回答")
    now = datetime.now(timezone.utc)
    audio_id = payload.audio_id if isinstance(payload, AudioAnswer) else None
    if audio_id is not None:
        bind_audio(db, owner_id, interview_id, question.id, audio_id, now)
    answer = InterviewAnswer(
        interview_id=interview.id, interview_question_id=question.id,
        mode=payload.mode, audio_id=audio_id,
        status="transcription_pending" if isinstance(payload, AudioAnswer) else "ready",
        text=None if isinstance(payload, AudioAnswer) else payload.text,
        text_source=None if isinstance(payload, AudioAnswer) else "typed",
        submitted_at=now, updated_at=now,
    )
    interview.updated_at = now
    db.add(answer)
    db.flush()
    event_id = _enqueue_advance(db, interview)
    transcription_id = None
    if audio_id is not None:
        from app.modules.interviews.transcription import enqueue_transcription

        transcription_id = enqueue_transcription(db, answer)
        answer.updated_at = datetime.now(timezone.utc)
        db.flush()
    result = AnswerResponse.model_validate(answer)
    db.commit()
    dispatch_job(event_id)
    if transcription_id is not None:
        dispatch_job(transcription_id)
    return 201, result
