from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Response

from app.api.dependencies import CurrentUser, Database
from app.api.idempotency import IdempotencyKey
from app.api.pagination import Cursor, Page, PageLimit, Search
from app.core.security import require_same_origin
from app.modules.collection import service
from app.modules.collection.schemas import (
    CollectionCreate, CollectionTaskResponse, FavoritePatch, MaterialResponse, MaterialSummary,
    ToolCallResponse,
)


def prevent_private_cache(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(tags=["网页采集"], dependencies=[Depends(prevent_private_cache)])
origin_required = [Depends(require_same_origin)]
TaskId = Annotated[UUID, Path(alias="taskId")]
MaterialId = Annotated[UUID, Path(alias="materialId")]


@router.get("/collection-tasks", response_model=Page[CollectionTaskResponse], operation_id="listCollectionTasks")
def list_tasks(user: CurrentUser, db: Database, cursor: Cursor = None, limit: PageLimit = 20):
    return service.list_tasks(db, user.id, limit=limit, cursor=cursor)


@router.post(
    "/collection-tasks", response_model=CollectionTaskResponse, status_code=202,
    operation_id="createCollectionTask", dependencies=origin_required,
)
def create_task(body: CollectionCreate, key: IdempotencyKey, response: Response, user: CurrentUser, db: Database):
    result = service.create_task(db, user.id, body, key)
    response.headers["Location"] = f"/api/v1/collection-tasks/{result['id']}"
    return result


@router.get("/collection-tasks/{taskId}", response_model=CollectionTaskResponse, operation_id="getCollectionTask")
def get_task(task_id: TaskId, user: CurrentUser, db: Database):
    return service.get_task(db, user.id, task_id)


@router.post(
    "/collection-tasks/{taskId}/retry", response_model=CollectionTaskResponse, status_code=202,
    operation_id="retryCollectionTask", dependencies=origin_required,
)
def retry_task(task_id: TaskId, key: IdempotencyKey, response: Response, user: CurrentUser, db: Database):
    result = service.retry_task(db, user.id, task_id, key)
    response.headers["Location"] = f"/api/v1/collection-tasks/{task_id}"
    return result


@router.get(
    "/collection-tasks/{taskId}/tool-calls", response_model=Page[ToolCallResponse],
    operation_id="listCollectionToolCalls",
)
def list_tool_calls(
    task_id: TaskId, user: CurrentUser, db: Database, cursor: Cursor = None, limit: PageLimit = 20,
):
    return service.list_tool_calls(db, user.id, task_id, limit=limit, cursor=cursor)


@router.get(
    "/collection-tasks/{taskId}/materials", response_model=Page[MaterialSummary],
    operation_id="listCollectionTaskMaterials",
)
def list_task_materials(
    task_id: TaskId, user: CurrentUser, db: Database, cursor: Cursor = None, limit: PageLimit = 20,
):
    return service.list_task_materials(db, user.id, task_id, limit=limit, cursor=cursor)


@router.get("/collected-materials", response_model=Page[MaterialSummary], operation_id="listCollectedMaterials")
def list_materials(
    user: CurrentUser, db: Database, cursor: Cursor = None, limit: PageLimit = 20,
    q: Search = None, favorite: bool | None = None,
):
    return service.list_materials(db, user.id, q=q, favorite=favorite, limit=limit, cursor=cursor)


@router.get("/collected-materials/{materialId}", response_model=MaterialResponse, operation_id="getCollectedMaterial")
def get_material(material_id: MaterialId, user: CurrentUser, db: Database):
    return service.get_material(db, user.id, material_id)


@router.patch(
    "/collected-materials/{materialId}", response_model=MaterialSummary,
    operation_id="setMaterialFavorite", dependencies=origin_required,
)
def set_favorite(material_id: MaterialId, body: FavoritePatch, user: CurrentUser, db: Database):
    return service.set_favorite(db, user.id, material_id, body.favorite)
