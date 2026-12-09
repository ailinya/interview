from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import cast, delete, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.api.pagination import filter_by_name, paginate
from app.core.errors import Problem, resource_not_found, validation_problem
from app.modules.auth.models import User
from app.modules.jobs.models import Job
from app.modules.question_generation.models import GeneratedQuestion
from app.modules.question_generation.schemas import (
    Question, QuestionSetCreate, QuestionSetDetail, QuestionSetPatch, QuestionSetSummary, SavedQuestionPatch,
)
from app.modules.question_generation.service import JOB_KIND, question_response
from app.modules.saved_questions.models import QuestionSet, QuestionSetItem, SavedQuestion


def _related_not_found() -> Problem:
    return Problem(404, "RELATED_RESOURCE_NOT_FOUND", "关联题目不存在或当前账号不可见")


def _lock_writes(db: Session, owner_id: UUID) -> None:
    db.execute(select(User.id).where(User.id == owner_id).with_for_update()).scalar_one()


def _question(db: Session, row: SavedQuestion) -> Question:
    return question_response(db, row.owner_id, row.id, row.content, row.created_at, row.updated_at)


def _visible_replay(db: Session, owner_id: UUID, payload: dict) -> Question:
    row = Question.model_validate(payload)
    return question_response(db, owner_id, row.id, payload, row.created_at, row.updated_at)


def _find_saved(db: Session, owner_id: UUID, ids: list[UUID]) -> dict[UUID, SavedQuestion]:
    return {row.id: row for row in db.scalars(select(SavedQuestion).where(
        SavedQuestion.owner_id == owner_id, SavedQuestion.id.in_(ids),
    ))}


def _owned_question(db: Session, owner_id: UUID, question_id: UUID) -> SavedQuestion:
    row = db.scalar(select(SavedQuestion).where(SavedQuestion.owner_id == owner_id, SavedQuestion.id == question_id))
    if row is None:
        raise resource_not_found()
    return row


def get_saved_questions_for_scope(db: Session, owner_id: UUID, question_ids: list[UUID]) -> list[Question]:
    rows = _find_saved(db, owner_id, question_ids)
    if any(question_id not in rows for question_id in question_ids):
        raise _related_not_found()
    return [_question(db, rows[question_id]) for question_id in question_ids]


def get_saved_question(db: Session, owner_id: UUID, question_id: UUID) -> Question:
    return _question(db, _owned_question(db, owner_id, question_id))


def list_saved_questions(
    db: Session, owner_id: UUID, *, limit: int, cursor: str | None, q: str | None,
    source_type: str | None, knowledge_point: str | None, difficulty: str | None, question_type: str | None,
):
    for field, value in (("knowledgePoint", knowledge_point), ("questionType", question_type)):
        if value is not None and "\0" in value:
            raise validation_problem([{"location": "query", "field": field, "message": "筛选值不能包含空字符"}])
    statement = filter_by_name(
        select(SavedQuestion).where(SavedQuestion.owner_id == owner_id),
        SavedQuestion.content["prompt"].as_string(), q,
    )
    if source_type is not None:
        statement = statement.where(SavedQuestion.content["source"]["type"].as_string() == source_type)
    if knowledge_point is not None:
        statement = statement.where(cast(SavedQuestion.content["knowledgePoints"], JSONB).contains([knowledge_point]))
    if difficulty is not None:
        statement = statement.where(SavedQuestion.content["difficulty"].as_string() == difficulty)
    if question_type is not None:
        statement = statement.where(SavedQuestion.content["questionType"].as_string() == question_type)
    result = paginate(
        db, statement, SavedQuestion, SavedQuestion.updated_at, limit=limit, cursor=cursor,
        scope=("saved_questions", owner_id, q, source_type, knowledge_point, difficulty, question_type),
        descending=True,
    )
    result["items"] = [_question(db, row) for row in result["items"]]
    return result


def _save_generated(db: Session, owner_id: UUID, generated_id: UUID) -> tuple[SavedQuestion, bool]:
    generated = db.scalar(
        select(GeneratedQuestion).join(Job, Job.id == GeneratedQuestion.generation_id).where(
            GeneratedQuestion.id == generated_id, Job.owner_id == owner_id,
            Job.kind == JOB_KIND, Job.status == "succeeded",
        )
    )
    if generated is None:
        raise _related_not_found()
    row = db.scalar(select(SavedQuestion).where(
        SavedQuestion.owner_id == owner_id, SavedQuestion.generated_question_id == generated.id,
    ))
    if row is not None:
        return row, False
    row = SavedQuestion(owner_id=owner_id, generated_question_id=generated.id, content=generated.content)
    db.add(row)
    db.flush()
    return row, True


def save_question(db: Session, owner_id: UUID, generated_id: UUID, key: str) -> tuple[Question, bool]:
    fingerprint = request_fingerprint({"questionId": str(generated_id)})
    replay_key = (owner_id, "saveQuestion", "", key, fingerprint)
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return _visible_replay(db, owner_id, replay["question"]), replay["created"]
    _lock_writes(db, owner_id)
    row, created = _save_generated(db, owner_id, generated_id)
    question = _question(db, row)
    save_replay(db, *replay_key, {"question": question.model_dump(mode="json", by_alias=True), "created": created})
    db.commit()
    return question, created


def patch_question(db: Session, owner_id: UUID, question_id: UUID, payload: SavedQuestionPatch) -> Question:
    _lock_writes(db, owner_id)
    row = _owned_question(db, owner_id, question_id)
    row.content = {**row.content, **payload.model_dump(mode="json", by_alias=True, exclude_unset=True)}
    db.flush()
    question = _question(db, row)
    db.commit()
    return question


def delete_question(db: Session, owner_id: UUID, question_id: UUID) -> None:
    _lock_writes(db, owner_id)
    row = _owned_question(db, owner_id, question_id)
    if db.scalar(select(QuestionSetItem.question_id).where(QuestionSetItem.question_id == row.id).limit(1)):
        raise Problem(409, "QUESTION_IN_USE", "题目仍被题目集引用")
    db.delete(row)
    db.commit()


def _owned_set(db: Session, owner_id: UUID, set_id: UUID) -> QuestionSet:
    row = db.scalar(select(QuestionSet).where(QuestionSet.owner_id == owner_id, QuestionSet.id == set_id))
    if row is None:
        raise resource_not_found()
    return row


def _set_members(db: Session, owner_id: UUID, set_id: UUID) -> list[SavedQuestion]:
    return list(db.scalars(select(SavedQuestion).join(QuestionSetItem).where(
        QuestionSetItem.question_set_id == set_id, SavedQuestion.owner_id == owner_id,
    ).order_by(QuestionSetItem.position)))


def _summary(row: QuestionSet, members: list[SavedQuestion]) -> QuestionSetSummary:
    first = members[0].content
    return QuestionSetSummary(
        id=row.id, name=row.name, question_count=len(members), created_at=row.created_at, updated_at=row.updated_at,
        source=first["source"] if all(member.content["source"] == first["source"] for member in members) else None,
        difficulty=first["difficulty"] if all(member.content["difficulty"] == first["difficulty"] for member in members) else None,
    )


def _detail(db: Session, row: QuestionSet, members: list[SavedQuestion]) -> QuestionSetDetail:
    return QuestionSetDetail(**_summary(row, members).model_dump(mode="json", by_alias=True),
                             questions=[_question(db, member) for member in members])


def get_question_set(db: Session, owner_id: UUID, set_id: UUID) -> QuestionSetDetail:
    rows = db.execute(
        select(QuestionSet, SavedQuestion)
        .join(QuestionSetItem, QuestionSetItem.question_set_id == QuestionSet.id)
        .join(SavedQuestion, SavedQuestion.id == QuestionSetItem.question_id)
        .where(QuestionSet.owner_id == owner_id, QuestionSet.id == set_id, SavedQuestion.owner_id == owner_id)
        .order_by(QuestionSetItem.position)
    ).all()
    if not rows:
        raise resource_not_found()
    return _detail(db, rows[0][0], [member for _, member in rows])


def list_question_sets(db: Session, owner_id: UUID, *, limit: int, cursor: str | None, q: str | None):
    statement = filter_by_name(select(QuestionSet).where(QuestionSet.owner_id == owner_id), QuestionSet.name, q)
    # Keep the page's sets present while loading their membership in a second statement.
    statement = statement.with_for_update(read=True, of=QuestionSet)
    result = paginate(
        db, statement,
        QuestionSet, QuestionSet.updated_at, limit=limit, cursor=cursor,
        scope=("question_sets", owner_id, q), descending=True,
    )
    rows = result["items"]
    members_by_set: dict[UUID, list[SavedQuestion]] = {row.id: [] for row in rows}
    if members_by_set:
        members = db.execute(select(QuestionSetItem.question_set_id, SavedQuestion)
                             .join(SavedQuestion, SavedQuestion.id == QuestionSetItem.question_id)
                             .where(QuestionSetItem.question_set_id.in_(members_by_set), SavedQuestion.owner_id == owner_id)
                             .order_by(QuestionSetItem.question_set_id, QuestionSetItem.position))
        for set_id, member in members:
            members_by_set[set_id].append(member)
    result["items"] = [_summary(row, members_by_set[row.id]) for row in rows if members_by_set[row.id]]
    return result


def _replace_members(db: Session, row: QuestionSet, question_ids: list[UUID], *, save_generated: bool) -> None:
    existing = _find_saved(db, row.owner_id, question_ids)
    member_ids = []
    for question_id in question_ids:
        member = existing.get(question_id)
        if member is None:
            if not save_generated:
                raise _related_not_found()
            member, _ = _save_generated(db, row.owner_id, question_id)
        member_ids.append(member.id)
    if len(member_ids) != len(set(member_ids)):
        raise validation_problem([{"location": "body", "field": "questionIds", "message": "题目不能重复"}])
    db.execute(delete(QuestionSetItem).where(QuestionSetItem.question_set_id == row.id))
    db.add_all(
        QuestionSetItem(question_set_id=row.id, question_id=member_id, position=position)
        for position, member_id in enumerate(member_ids, start=1)
    )
    row.updated_at = datetime.now(timezone.utc)
    db.flush()


def create_question_set(db: Session, owner_id: UUID, payload: QuestionSetCreate, key: str) -> QuestionSetDetail:
    fingerprint = request_fingerprint(payload.model_dump(mode="json", by_alias=True))
    replay_key = (owner_id, "createQuestionSet", "", key, fingerprint)
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return QuestionSetDetail.model_validate({
            **replay, "questions": [_visible_replay(db, owner_id, item) for item in replay["questions"]],
        })
    _lock_writes(db, owner_id)
    row = QuestionSet(owner_id=owner_id, name=payload.name)
    db.add(row)
    db.flush()
    _replace_members(db, row, payload.question_ids, save_generated=True)
    result = _detail(db, row, _set_members(db, owner_id, row.id))
    save_replay(db, *replay_key, result.model_dump(mode="json", by_alias=True))
    db.commit()
    return result


def patch_question_set(
    db: Session, owner_id: UUID, set_id: UUID, payload: QuestionSetPatch,
) -> QuestionSetDetail:
    _lock_writes(db, owner_id)
    row = _owned_set(db, owner_id, set_id)
    if payload.name is not None:
        row.name = payload.name
    if payload.question_ids is not None:
        _replace_members(db, row, payload.question_ids, save_generated=False)
    db.flush()
    result = _detail(db, row, _set_members(db, owner_id, row.id))
    db.commit()
    return result


def delete_question_set(db: Session, owner_id: UUID, set_id: UUID) -> None:
    _lock_writes(db, owner_id)
    db.delete(_owned_set(db, owner_id, set_id))
    db.commit()
