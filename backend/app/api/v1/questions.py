from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Response

from app.api.dependencies import CurrentUser, Database
from app.api.idempotency import IdempotencyKey
from app.api.pagination import Cursor, Page, PageLimit, Search
from app.api.v1.knowledge_bases import origin_required, prevent_private_cache
from app.modules.question_generation import service as generations
from app.modules.question_generation.schemas import (
    Difficulty, Question, QuestionGenerationCreate, QuestionGenerationStatus,
    QuestionSetCreate, QuestionSetDetail, QuestionSetPatch, QuestionSetSummary,
    SavedQuestionCreate, SavedQuestionPatch, SourceType,
)
from app.modules.saved_questions import service as library


router = APIRouter(tags=["出题与题目集"], dependencies=[Depends(prevent_private_cache)])
GenerationId = Annotated[UUID, Path(alias="generationId")]
QuestionId = Annotated[UUID, Path(alias="questionId")]
SetId = Annotated[UUID, Path(alias="questionSetId")]


@router.post(
    "/questions/generations", status_code=202, response_model=QuestionGenerationStatus,
    operation_id="createQuestionGeneration", dependencies=origin_required,
)
def create_question_generation(
    payload: QuestionGenerationCreate, response: Response, db: Database, user: CurrentUser, key: IdempotencyKey,
):
    generation = generations.create_generation(db, user.id, payload, key)
    response.headers["Location"] = f"/api/v1/questions/generations/{generation.id}"
    return generation


@router.get(
    "/questions/generations/{generationId}", response_model=QuestionGenerationStatus,
    operation_id="getQuestionGeneration",
)
def get_question_generation(generation_id: GenerationId, db: Database, user: CurrentUser):
    return generations.get_generation(db, user.id, generation_id)


@router.post(
    "/questions/generations/{generationId}/retry", status_code=202, response_model=QuestionGenerationStatus,
    operation_id="retryQuestionGeneration", dependencies=origin_required,
)
def retry_question_generation(
    generation_id: GenerationId, response: Response, db: Database, user: CurrentUser, key: IdempotencyKey,
):
    generation = generations.retry_generation(db, user.id, generation_id, key)
    response.headers["Location"] = f"/api/v1/questions/generations/{generation.id}"
    return generation


@router.get("/saved-questions", response_model=Page[Question], operation_id="listSavedQuestions")
def list_saved_questions(
    db: Database, user: CurrentUser, cursor: Cursor = None, limit: PageLimit = 20, q: Search = None,
    source_type: Annotated[SourceType | None, Query(alias="sourceType")] = None,
    knowledge_point: Annotated[str | None, Query(alias="knowledgePoint", min_length=1, max_length=120)] = None,
    difficulty: Difficulty | None = None,
    question_type: Annotated[str | None, Query(alias="questionType", min_length=1, max_length=80)] = None,
):
    return library.list_saved_questions(
        db, user.id, limit=limit, cursor=cursor, q=q, source_type=source_type,
        knowledge_point=knowledge_point, difficulty=difficulty, question_type=question_type,
    )


@router.post(
    "/saved-questions", status_code=201, response_model=Question, operation_id="saveQuestion",
    dependencies=origin_required, responses={200: {"model": Question}},
)
def save_question(payload: SavedQuestionCreate, response: Response, db: Database, user: CurrentUser, key: IdempotencyKey):
    question, created = library.save_question(db, user.id, payload.question_id, key)
    if created:
        response.headers["Location"] = f"/api/v1/saved-questions/{question.id}"
    else:
        response.status_code = 200
    return question


@router.get("/saved-questions/{questionId}", response_model=Question, operation_id="getSavedQuestion")
def get_saved_question(question_id: QuestionId, db: Database, user: CurrentUser):
    return library.get_saved_question(db, user.id, question_id)


@router.patch(
    "/saved-questions/{questionId}", response_model=Question, operation_id="updateSavedQuestion",
    dependencies=origin_required,
)
def update_saved_question(question_id: QuestionId, payload: SavedQuestionPatch, db: Database, user: CurrentUser):
    return library.patch_question(db, user.id, question_id, payload)


@router.delete(
    "/saved-questions/{questionId}", status_code=204, operation_id="deleteSavedQuestion",
    dependencies=origin_required,
)
def delete_saved_question(question_id: QuestionId, db: Database, user: CurrentUser):
    library.delete_question(db, user.id, question_id)


@router.get("/question-sets", response_model=Page[QuestionSetSummary], operation_id="listQuestionSets")
def list_question_sets(db: Database, user: CurrentUser, cursor: Cursor = None, limit: PageLimit = 20, q: Search = None):
    return library.list_question_sets(db, user.id, limit=limit, cursor=cursor, q=q)


@router.post(
    "/question-sets", status_code=201, response_model=QuestionSetDetail, operation_id="createQuestionSet",
    dependencies=origin_required,
)
def create_question_set(
    payload: QuestionSetCreate, response: Response, db: Database, user: CurrentUser, key: IdempotencyKey,
):
    question_set = library.create_question_set(db, user.id, payload, key)
    response.headers["Location"] = f"/api/v1/question-sets/{question_set.id}"
    return question_set


@router.get("/question-sets/{questionSetId}", response_model=QuestionSetDetail, operation_id="getQuestionSet")
def get_question_set(set_id: SetId, db: Database, user: CurrentUser):
    return library.get_question_set(db, user.id, set_id)


@router.patch(
    "/question-sets/{questionSetId}", response_model=QuestionSetDetail, operation_id="updateQuestionSet",
    dependencies=origin_required,
)
def update_question_set(set_id: SetId, payload: QuestionSetPatch, db: Database, user: CurrentUser):
    return library.patch_question_set(db, user.id, set_id, payload)


@router.delete(
    "/question-sets/{questionSetId}", status_code=204, operation_id="deleteQuestionSet",
    dependencies=origin_required,
)
def delete_question_set(set_id: SetId, db: Database, user: CurrentUser):
    library.delete_question_set(db, user.id, set_id)
