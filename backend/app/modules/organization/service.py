from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.api.pagination import filter_by_name, paginate
from app.core.errors import Problem, resource_not_found
from app.modules.auth.models import User
from app.modules.jobs.models import Job
from app.modules.jobs.service import dispatch_job, enqueue, requeue
from app.modules.organization.models import Article, ArticleVersion, OrganizationSource, OrganizationTask
from app.modules.organization.schemas import (
    ArticleDeletion, ArticleDeletionResult, ArticleDetail, ArticlePatch, ArticleSource,
    ArticleSummary, ArticleVersionDetail, ArticleVersionSummary, OrganizationCreate,
    OrganizationStatus, SelectedArticleDeletion,
)


JOB_KIND = "organization"
NEW_TASKS_PER_MINUTE = 15


def related_not_found() -> Problem:
    return Problem(404, "RELATED_RESOURCE_NOT_FOUND", "关联资源不存在或当前账号不可见")


def _task_status(job: Job) -> OrganizationStatus:
    return OrganizationStatus(
        id=job.id, status=job.status, article_id=job.result_ref, failure=job.failure,
        created_at=job.created_at, updated_at=job.updated_at,
    )


def create_task(
    db: Session, owner_id: UUID, payload: OrganizationCreate, key: str
) -> OrganizationStatus:
    from app.modules.collection.service import get_owned_materials

    operation = "createOrganization"
    fingerprint = request_fingerprint(payload.model_dump(mode="json"))
    replay = find_replay(db, owner_id, operation, "", key, fingerprint)
    if replay is not None:
        return OrganizationStatus.model_validate(replay)

    # Serialize admissions for the account before checking its rolling limit.
    db.execute(select(User.id).where(User.id == owner_id).with_for_update()).scalar_one()
    recent = db.scalar(select(func.count()).select_from(Job).where(
        Job.owner_id == owner_id, Job.kind == JOB_KIND,
        Job.created_at > datetime.now(timezone.utc) - timedelta(minutes=1),
    ))
    if recent >= NEW_TASKS_PER_MINUTE:
        raise Problem(429, "RATE_LIMITED", "新建整理任务过于频繁，请稍后重试")

    try:
        materials = get_owned_materials(db, owner_id, payload.material_ids)
    except Problem as error:
        if error.status == 404:
            raise related_not_found() from None
        raise
    previous_task_id = select(Job.id).where(
        Job.owner_id == owner_id, Job.kind == JOB_KIND, Job.status == "succeeded",
    ).order_by(Job.created_at.desc(), Job.id.desc()).limit(1).scalar_subquery()
    previous_material_ids = set(db.scalars(
        select(OrganizationSource.material_id).where(OrganizationSource.task_id == previous_task_id)
    ))
    materials = [material for material in materials if material.id not in previous_material_ids]
    if not materials:
        raise Problem(409, "ORGANIZATION_NO_NEW_MATERIALS", "所选素材上一次已整理，请选择其他素材")
    job = enqueue(db, owner_id=owner_id, kind=JOB_KIND, payload={}, stage="queued")
    db.add(OrganizationTask(
        id=job.id, configuration=payload.model_dump(mode="json", exclude={"material_ids"})
    ))
    db.flush()
    db.add_all(
        OrganizationSource(
            task_id=job.id, number=number, material_id=material.id, title=material.title,
            url=material.source_url, body=material.body_text,
        )
        for number, material in enumerate(materials, start=1)
    )
    result = _task_status(job)
    save_replay(db, owner_id, operation, "", key, fingerprint, result.model_dump(mode="json"))
    db.commit()
    dispatch_job(result.id)
    return result


def _owned_task(db: Session, owner_id: UUID, task_id: UUID, *, lock=False) -> Job:
    query = select(Job).join(OrganizationTask, OrganizationTask.id == Job.id).where(
        Job.id == task_id, Job.owner_id == owner_id, Job.kind == JOB_KIND
    )
    if lock:
        query = query.with_for_update(of=Job).execution_options(populate_existing=True)
    job = db.scalar(query)
    if job is None:
        raise resource_not_found()
    return job


def get_task(db: Session, owner_id: UUID, task_id: UUID) -> OrganizationStatus:
    return _task_status(_owned_task(db, owner_id, task_id))


def retry_task(db: Session, owner_id: UUID, task_id: UUID, key: str) -> OrganizationStatus:
    operation, resource = "retryOrganization", str(task_id)
    fingerprint = request_fingerprint({})
    replay = find_replay(db, owner_id, operation, resource, key, fingerprint)
    job = _owned_task(db, owner_id, task_id, lock=True)
    if replay is not None:
        return OrganizationStatus.model_validate(replay)
    if job.status != "failed" or not job.failure or not job.failure["retryable"]:
        raise Problem(409, "INVALID_STATE", "当前整理任务无法重试")
    requeue(db, job, stage="queued")
    db.flush()
    result = _task_status(job)
    save_replay(db, owner_id, operation, resource, key, fingerprint, result.model_dump(mode="json"))
    db.commit()
    dispatch_job(task_id)
    return result


def sources_for_task(db: Session, task_id: UUID) -> list[OrganizationSource]:
    return list(db.scalars(
        select(OrganizationSource).where(OrganizationSource.task_id == task_id)
        .order_by(OrganizationSource.number)
    ))


def source_references(db: Session, task_id: UUID) -> list[ArticleSource]:
    return [
        ArticleSource(material_id=material_id, title=title, url=url)
        for material_id, title, url in db.execute(
            select(OrganizationSource.material_id, OrganizationSource.title, OrganizationSource.url)
            .where(OrganizationSource.task_id == task_id).order_by(OrganizationSource.number)
        )
    ]


def _visible_articles(owner_id: UUID):
    return select(Article).where(Article.owner_id == owner_id, Article.deleted_at.is_(None))


def owned_article(db: Session, owner_id: UUID, article_id: UUID, *, lock=False) -> Article:
    query = _visible_articles(owner_id).where(Article.id == article_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    article = db.scalar(query)
    if article is None:
        raise resource_not_found()
    return article


def article_version(db: Session, article_id: UUID, version_id: UUID) -> ArticleVersion | None:
    return db.scalar(select(ArticleVersion).where(
        ArticleVersion.article_id == article_id, ArticleVersion.id == version_id,
    ))


def _article_detail(
    db: Session, article: Article, version: ArticleVersion
) -> ArticleDetail:
    return ArticleDetail(
        **ArticleSummary.model_validate(article).model_dump(),
        markdown=version.markdown, sources=source_references(db, article.task_id),
    )


def article_etag(version_id: UUID) -> str:
    return f'"{version_id}"'


def get_article(db: Session, owner_id: UUID, article_id: UUID) -> ArticleDetail:
    article = owned_article(db, owner_id, article_id)
    return _article_detail(db, article, db.get(ArticleVersion, article.current_version_id))


def list_articles(db: Session, owner_id: UUID, limit: int, cursor: str | None, q: str | None):
    query = filter_by_name(_visible_articles(owner_id), Article.title, q)
    return paginate(
        db, query, Article, Article.updated_at, limit=limit, cursor=cursor,
        scope=("articles", owner_id, q), descending=True,
    )


def list_versions(
    db: Session, owner_id: UUID, article_id: UUID, limit: int, cursor: str | None
):
    owned_article(db, owner_id, article_id)
    return paginate(
        db, select(ArticleVersion).where(ArticleVersion.article_id == article_id),
        ArticleVersion, ArticleVersion.version, limit=limit, cursor=cursor,
        scope=("article_versions", owner_id, article_id), descending=True,
    )


def get_version(
    db: Session, owner_id: UUID, article_id: UUID, version_id: UUID
) -> ArticleVersionDetail:
    article = owned_article(db, owner_id, article_id)
    version = article_version(db, article_id, version_id)
    if version is None:
        raise resource_not_found()
    return ArticleVersionDetail(
        **ArticleVersionSummary.model_validate(version).model_dump(),
        summary=version.summary, markdown=version.markdown,
        sources=source_references(db, article.task_id),
    )


def update_article(
    db: Session, owner_id: UUID, article_id: UUID, payload: ArticlePatch, if_match: str | None
) -> ArticleDetail:
    article = owned_article(db, owner_id, article_id, lock=True)
    if if_match is None:
        raise Problem(428, "ARTICLE_VERSION_REQUIRED", "保存文章前须提供最近读取的 ETag")
    if article_etag(article.current_version_id) != if_match:
        raise Problem(412, "ARTICLE_VERSION_CONFLICT", "文章已有更新版本")
    current = db.get(ArticleVersion, article.current_version_id)
    title = current.title if payload.title is None else payload.title
    markdown = current.markdown if payload.markdown is None else payload.markdown
    if (title, markdown) == (current.title, current.markdown):
        return _article_detail(db, article, current)

    version = ArticleVersion(
        id=uuid4(), article_id=article_id, version=current.version + 1, title=title,
        summary=current.summary, markdown=markdown, outline_data=current.outline_data,
    )
    db.add(version)
    article.current_version_id = version.id
    article.title = title
    db.flush()
    result = _article_detail(db, article, version)
    db.commit()
    return result


def delete_article(db: Session, owner_id: UUID, article_id: UUID) -> None:
    article = owned_article(db, owner_id, article_id, lock=True)
    article.deleted_at = datetime.now(timezone.utc)
    db.commit()


def delete_articles(
    db: Session, owner_id: UUID, payload: ArticleDeletion, key: str
) -> ArticleDeletionResult:
    operation = "deleteArticles"
    selected_ids = (
        sorted(payload.article_ids) if isinstance(payload, SelectedArticleDeletion) else None
    )
    fingerprint = request_fingerprint(
        {"scope": payload.scope, "ids": [str(value) for value in selected_ids or []]}
    )
    replay = find_replay(db, owner_id, operation, "", key, fingerprint)
    if replay is not None:
        return ArticleDeletionResult.model_validate(replay)
    query = _visible_articles(owner_id)
    if selected_ids is not None:
        query = query.where(Article.id.in_(selected_ids))
    articles = list(db.scalars(query.order_by(Article.id).with_for_update()))
    if selected_ids is not None and len(articles) != len(selected_ids):
        raise related_not_found()
    deleted_at = datetime.now(timezone.utc)
    for article in articles:
        article.deleted_at = deleted_at
    result = ArticleDeletionResult(deleted_count=len(articles))
    save_replay(db, owner_id, operation, "", key, fingerprint, result.model_dump(mode="json"))
    db.commit()
    return result
