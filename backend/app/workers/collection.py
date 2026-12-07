from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.infrastructure.database.checkpoints import postgres_checkpointer
from app.modules.collection.execution import CollectionExecution
from app.modules.collection.models import CollectionTask
from app.modules.collection.workflow import compile_collection
from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, worker_engine


def process_collection_job(job_id: UUID, attempt: int) -> None:
    engine = worker_engine()
    with Session(engine) as db:
        task = db.scalar(select(CollectionTask).join(Job, CollectionTask.job_id == Job.id).where(
            CollectionTask.job_id == job_id, CollectionTask.owner_id == Job.owner_id,
            Job.attempt == attempt, Job.status == "running",
        ))
        if task is None:
            raise JobError("COLLECTION_TASK_NOT_FOUND", "采集任务记录不可用", retryable=False)
        run = CollectionExecution(engine, task, attempt)
    # The P1 dispatcher already holds the per-job advisory lock throughout this call.
    run.seal_interrupted_calls()
    config = {"configurable": {"thread_id": f"collection:{run.task_id}"}, "recursion_limit": 32}
    with postgres_checkpointer(get_settings().database_url) as checkpointer:
        graph = compile_collection(run, checkpointer)
        snapshot = graph.get_state(config)
        if snapshot.values.get("attempt") != attempt:
            state = graph.invoke({"task_id": str(run.task_id), "attempt": attempt}, config, durability="sync")
        elif snapshot.next:
            state = graph.invoke(None, config, durability="sync")
        else:
            state = snapshot.values
    if failure := state.get("failure"):
        raise JobError(failure["code"], failure["message"], retryable=failure["retryable"])
