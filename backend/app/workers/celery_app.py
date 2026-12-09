from uuid import UUID

from celery import Celery

from app.core.config import get_settings
from app.modules.jobs.service import recover_dispatches, run_job


celery_app = Celery("zhiyu", broker=get_settings().celery_broker_url)
celery_app.conf.update(
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_timeout=3,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_connect_timeout": 3, "socket_timeout": 3},
    beat_schedule={
        "recover-job-dispatches": {"task": "zhiyu.recover_dispatches", "schedule": 30.0}
    },
)


@celery_app.task(name="zhiyu.execute_job")
def execute_job(job_id: str, attempt: int) -> None:
    run_job(UUID(job_id), attempt)


@celery_app.task(name="zhiyu.recover_dispatches")
def recover_job_dispatches() -> None:
    from app.modules.interviews.audio import expire_unsubmitted_audio

    recover_dispatches()
    expire_unsubmitted_audio()
