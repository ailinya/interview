from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, worker_engine
from app.modules.organization import generation, service
from app.modules.organization.models import Article, ArticleVersion, OrganizationTask


def _running_job(db: Session, job_id: UUID, attempt: int) -> Job | None:
    job = db.get(Job, job_id, with_for_update=True)
    if job and job.kind == service.JOB_KIND and job.status == "running" and job.attempt == attempt:
        return job
    return None


def process_organization_job(job_id: UUID, attempt: int) -> None:
    engine = worker_engine()
    with Session(engine) as db, db.begin():
        job = _running_job(db, job_id, attempt)
        if job is None or job.result_ref is not None:
            return
        task = db.get(OrganizationTask, job.id)
        if task is None:
            raise JobError("RELATED_RESOURCE_NOT_FOUND", "整理任务配置不存在", retryable=False)
        configuration = task.configuration
        materials = [
            {"number": source.number, "title": source.title, "body": source.body, "url": source.url}
            for source in service.sources_for_task(db, task.id)
        ]
        if not materials:
            raise JobError("RELATED_RESOURCE_NOT_FOUND", "整理任务缺少素材快照", retryable=False)
        job.stage = "generate"
        job.progress = 20

    result = generation.generate_article(configuration, materials)
    markdown = generation.append_sources(result.markdown, materials)
    title = configuration.get("title") or result.title.strip()
    details = result.model_dump(mode="json", exclude={"title", "markdown", "summary"})

    with Session(engine) as db, db.begin():
        job = _running_job(db, job_id, attempt)
        if job is None or job.result_ref is not None:
            return
        article_id, version_id = uuid4(), uuid4()
        db.add(Article(
            id=article_id, owner_id=job.owner_id, task_id=job.id, title=title,
            summary=result.summary, current_version_id=version_id,
        ))
        db.flush()
        db.add(ArticleVersion(
            id=version_id, article_id=article_id, version=1, title=title,
            summary=result.summary, markdown=markdown, outline_data=details,
        ))
        job.result_ref = str(article_id)
        job.stage = "completed"
