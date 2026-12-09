from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Response

from app.api.dependencies import CurrentUser, Database
from app.api.idempotency import IdempotencyKey
from app.api.v1.knowledge_bases import origin_required, prevent_private_cache
from app.modules.interviews import evaluation
from app.modules.interviews.evaluation_schemas import EvaluationStatus


router = APIRouter(tags=["面试与报告"], dependencies=[Depends(prevent_private_cache)])
EvaluationId = Annotated[UUID, Path(alias="evaluationId")]


@router.get("/evaluations/{evaluationId}", response_model=EvaluationStatus, operation_id="getEvaluation")
def get_evaluation(evaluation_id: EvaluationId, user: CurrentUser, db: Database):
    return evaluation.get_evaluation(db, user.id, evaluation_id)


@router.post(
    "/evaluations/{evaluationId}/retry", response_model=EvaluationStatus, status_code=202,
    operation_id="retryEvaluation", dependencies=origin_required,
)
def retry_evaluation(evaluation_id: EvaluationId, response: Response, user: CurrentUser, db: Database, key: IdempotencyKey):
    result = evaluation.retry_evaluation(db, user.id, evaluation_id, key)
    response.headers["Location"] = f"/api/v1/evaluations/{result.id}"
    return result
