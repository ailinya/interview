from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.api.pagination import filter_by_name, paginate
from app.core.errors import Problem, resource_not_found
from app.modules.collection.models import (
    CollectedMaterial, CollectionTask, CollectionTaskMaterial, CollectionToolCall,
)
from app.modules.collection.schemas import CollectionCreate, CollectionTaskResponse
from app.modules.jobs.models import Job
from app.modules.jobs.service import dispatch_job, enqueue, requeue

JOB_KIND = "collection"


def _response(task: CollectionTask) -> CollectionTaskResponse:
    job = task.job
    result_status = task.result_status if job.status == "succeeded" else None
    failure = job.failure
    if result_status == "partial":
        failure = {
            "code": "COLLECTION_PARTIAL", "message": "部分采集步骤未完成，可用素材已保存",
            "retryable": task.retryable,
        }
    return CollectionTaskResponse(
        id=task.id, input=task.input, status=job.status,
        result_status=result_status,
        material_count=task.material_count, failed_source_count=task.failed_source_count,
        failure=failure, created_at=task.created_at, updated_at=job.updated_at,
    )


def _owned_task(db: Session, owner_id: UUID, task_id: UUID) -> CollectionTask:
    task = db.scalar(select(CollectionTask).where(
        CollectionTask.id == task_id, CollectionTask.owner_id == owner_id,
    ))
    if task is None:
        raise resource_not_found()
    return task


def get_task(db: Session, owner_id: UUID, task_id: UUID) -> CollectionTaskResponse:
    return _response(_owned_task(db, owner_id, task_id))


def list_tasks(db: Session, owner_id: UUID, *, limit: int, cursor: str | None) -> dict:
    page = paginate(
        db, select(CollectionTask).where(CollectionTask.owner_id == owner_id),
        CollectionTask, CollectionTask.created_at, limit=limit, cursor=cursor,
        scope=("collection_tasks", owner_id), descending=True,
    )
    page["items"] = [_response(task) for task in page["items"]]
    return page


def _accept(db: Session, task: CollectionTask, replay_key: tuple) -> dict:
    result = _response(task).model_dump(mode="json", by_alias=True)
    job_id = task.job_id
    save_replay(db, *replay_key, result)
    db.commit()
    dispatch_job(job_id)
    return result


def create_task(db: Session, owner_id: UUID, body: CollectionCreate, key: str) -> dict:
    payload = body.model_dump(mode="json", by_alias=True)
    replay_key = (owner_id, "createCollectionTask", "", key, request_fingerprint(payload))
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return replay
    # Serialize this account's admissions so parallel requests share the same quota.
    from app.modules.auth.models import User

    db.execute(select(User.id).where(User.id == owner_id).with_for_update()).scalar_one()
    recent = db.scalar(select(func.count()).select_from(CollectionTask).where(
        CollectionTask.owner_id == owner_id,
        CollectionTask.created_at > datetime.now(timezone.utc) - timedelta(minutes=1),
    ))
    if recent >= 15:
        raise Problem(429, "RATE_LIMITED", "新建采集任务过于频繁，请稍后重试")
    previous_task_id = select(CollectionTask.id).where(
        CollectionTask.owner_id == owner_id,
    ).order_by(CollectionTask.created_at.desc(), CollectionTask.id.desc()).limit(1).scalar_subquery()
    excluded_url_keys = list(db.scalars(
        select(CollectedMaterial.url_key).join(
            CollectionTaskMaterial, CollectionTaskMaterial.material_id == CollectedMaterial.id,
        ).where(
            CollectionTaskMaterial.task_id == previous_task_id,
            CollectionTaskMaterial.owner_id == owner_id,
            CollectedMaterial.owner_id == owner_id,
        ).order_by(CollectedMaterial.url_key)
    ))
    task_id = uuid4()
    job = enqueue(
        db, owner_id=owner_id, kind=JOB_KIND, stage="queued",
        payload={"taskId": str(task_id), "excludedUrlKeys": excluded_url_keys}, result_ref=str(task_id),
    )
    task = CollectionTask(id=task_id, owner_id=owner_id, job=job, input=payload)
    db.add(task)
    db.flush()
    return _accept(db, task, replay_key)


def retry_task(db: Session, owner_id: UUID, task_id: UUID, key: str) -> dict:
    task = _owned_task(db, owner_id, task_id)
    replay_key = (owner_id, "retryCollectionTask", str(task_id), key, request_fingerprint({}))
    replay = find_replay(db, *replay_key)
    if replay is not None:
        return replay
    job = db.get(Job, task.job_id, with_for_update=True, populate_existing=True)
    db.refresh(task)
    failed = job.status == "failed" and (job.failure or {}).get("retryable")
    partial = job.status == "succeeded" and task.result_status == "partial" and task.retryable
    if not (failed or partial):
        raise Problem(409, "INVALID_STATE", "只能重试包含可恢复错误的失败或部分成功任务")
    task.result_status = None
    requeue(db, job, stage="queued")
    return _accept(db, task, replay_key)


def list_tool_calls(db: Session, owner_id: UUID, task_id: UUID, *, limit: int, cursor: str | None) -> dict:
    _owned_task(db, owner_id, task_id)
    return paginate(
        db, select(CollectionToolCall).where(CollectionToolCall.task_id == task_id),
        CollectionToolCall, CollectionToolCall.sequence, limit=limit, cursor=cursor,
        scope=("collection_tool_calls", owner_id, task_id),
    )


def list_task_materials(
    db: Session, owner_id: UUID, task_id: UUID, *, limit: int, cursor: str | None,
) -> dict:
    _owned_task(db, owner_id, task_id)
    statement = select(CollectedMaterial).join(
        CollectionTaskMaterial, CollectionTaskMaterial.material_id == CollectedMaterial.id,
    ).where(
        CollectionTaskMaterial.task_id == task_id, CollectionTaskMaterial.owner_id == owner_id,
        CollectedMaterial.owner_id == owner_id,
    )
    return paginate(
        db, statement, CollectedMaterial, CollectedMaterial.collected_at, limit=limit,
        cursor=cursor, scope=("collection_task_materials", owner_id, task_id), descending=True,
    )


def list_materials(
    db: Session, owner_id: UUID, *, q: str | None, favorite: bool | None, limit: int,
    cursor: str | None,
) -> dict:
    statement = filter_by_name(
        select(CollectedMaterial).where(CollectedMaterial.owner_id == owner_id),
        CollectedMaterial.title, q,
    )
    if favorite is not None:
        statement = statement.where(CollectedMaterial.favorite == favorite)
    return paginate(
        db, statement, CollectedMaterial, CollectedMaterial.collected_at, limit=limit,
        cursor=cursor, scope=("collected_materials", owner_id, q, favorite), descending=True,
    )


def get_owned_materials(db: Session, owner_id: UUID, material_ids: list[UUID]) -> list[CollectedMaterial]:
    items = {material.id: material for material in db.scalars(select(CollectedMaterial).where(
        CollectedMaterial.id.in_(material_ids), CollectedMaterial.owner_id == owner_id,
    ))}
    if len(items) != len(set(material_ids)):
        raise resource_not_found()
    return [items[material_id] for material_id in material_ids]


def get_material(db: Session, owner_id: UUID, material_id: UUID) -> CollectedMaterial:
    return get_owned_materials(db, owner_id, [material_id])[0]


def set_favorite(
    db: Session, owner_id: UUID, material_id: UUID, favorite: bool,
) -> CollectedMaterial:
    material = db.scalar(select(CollectedMaterial).where(
        CollectedMaterial.id == material_id, CollectedMaterial.owner_id == owner_id,
    ).with_for_update())
    if material is None:
        raise resource_not_found()
    material.favorite = favorite
    db.commit()
    return material
