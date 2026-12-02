from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from test_p0_postgresql import postgres  # noqa: F401


def test_job_and_outbox_share_the_business_transaction(postgres):
    from app.modules.auth.models import User
    from app.modules.jobs.models import Job, JobDispatch
    from app.modules.jobs.service import enqueue

    with Session(postgres) as db:
        owner = User(username=f"p1_{uuid4().hex[:10]}", password_hash="unused", display_name="队列测试")
        db.add(owner)
        db.flush()
        job = enqueue(db, owner_id=owner.id, kind="test", payload={"item": "fixture"}, stage="queued")
        job_id = job.id
        assert db.scalar(select(JobDispatch).where(JobDispatch.job_id == job_id)) is not None
        db.rollback()

    with Session(postgres) as db:
        assert db.get(Job, job_id) is None
        assert db.scalar(select(JobDispatch).where(JobDispatch.job_id == job_id)) is None


def test_pending_delivery_can_be_republished_and_processed_once(postgres, monkeypatch):
    from app.modules.auth.models import User
    from app.modules.jobs.models import Job, JobDispatch
    from app.modules.jobs.service import dispatch_job, enqueue, recover_dispatches, run_job
    from app.workers.celery_app import execute_job

    with Session(postgres) as db:
        owner = User(username=f"p1_{uuid4().hex[:10]}", password_hash="unused", display_name="队列测试")
        db.add(owner)
        db.flush()
        job = enqueue(db, owner_id=owner.id, kind="test", payload={}, stage="queued")
        job_id = job.id
        db.commit()

    def unavailable(*args, **kwargs):
        raise ConnectionError("broker offline")

    monkeypatch.setattr(execute_job, "apply_async", unavailable)
    assert dispatch_job(job_id) is False
    messages = []
    monkeypatch.setattr(execute_job, "apply_async", lambda args, **kwargs: messages.append(args))
    assert recover_dispatches() == 1
    assert messages == [(str(job_id), 1)]
    calls = []
    run_job(job_id, 1, lambda *args: calls.append(args))
    run_job(job_id, 1, lambda *args: calls.append(args))
    assert calls == [(job_id, 1)]
    with Session(postgres) as db:
        assert db.get(Job, job_id).status == "succeeded"
        delivery = db.scalar(select(JobDispatch).where(JobDispatch.job_id == job_id))
        assert delivery.published_at is not None


def test_worker_resumes_a_running_job_after_it_releases_the_lock(postgres):
    from app.modules.auth.models import User
    from app.modules.jobs.models import Job
    from app.modules.jobs.service import enqueue, run_job

    with Session(postgres) as db:
        owner = User(username=f"p1_{uuid4().hex[:10]}", password_hash="unused", display_name="队列测试")
        db.add(owner)
        db.flush()
        job = enqueue(db, owner_id=owner.id, kind="test", payload={}, stage="parse")
        job_id = job.id
        db.commit()

    calls = []

    def interrupted(*args):
        run_job(job_id, 1, lambda *duplicate: calls.append(duplicate))
        raise KeyboardInterrupt

    import pytest

    with pytest.raises(KeyboardInterrupt):
        run_job(job_id, 1, interrupted)
    with Session(postgres) as db:
        assert db.get(Job, job_id).status == "running"
        assert db.get(Job, job_id).stage == "parse"
    run_job(job_id, 1, lambda *args: calls.append(args))
    assert calls == [(job_id, 1)]
