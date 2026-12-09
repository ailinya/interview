from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Response

from app.api.dependencies import CurrentUser, Database
from app.api.idempotency import IdempotencyKey
from app.api.pagination import Cursor, Page, PageLimit, Search
from app.api.v1.knowledge_bases import origin_required, prevent_private_cache
from app.modules.documents.schemas import DocumentSubmission
from app.modules.organization import imports, service
from app.modules.organization.schemas import (
    ArticleDeletion, ArticleDeletionResult, ArticleDetail, ArticleImportRequest, ArticlePatch,
    ArticleSummary, ArticleVersionDetail, ArticleVersionSummary, OrganizationCreate, OrganizationStatus,
)


router = APIRouter(tags=["文章整理"], dependencies=[Depends(prevent_private_cache)])
TaskId = Annotated[UUID, Path(alias="taskId")]
ArticleId = Annotated[UUID, Path(alias="articleId")]
VersionId = Annotated[UUID, Path(alias="articleVersionId")]
IfMatch = Annotated[str | None, Header(alias="If-Match", min_length=1, max_length=128)]


@router.post(
    "/material-organizations", status_code=202, response_model=OrganizationStatus,
    operation_id="createOrganization", dependencies=origin_required,
    responses={
        409: {"description": "幂等键冲突，或所选素材均已在上一次成功任务中整理"},
        429: {"description": "新建整理任务过于频繁，请稍后重试"},
    },
)
def create_organization(
    payload: OrganizationCreate, response: Response, db: Database, user: CurrentUser, key: IdempotencyKey
):
    task = service.create_task(db, user.id, payload, key)
    response.headers["Location"] = f"/api/v1/material-organizations/{task.id}"
    return task


@router.get(
    "/material-organizations/{taskId}", response_model=OrganizationStatus, operation_id="getOrganization",
)
def get_organization(task_id: TaskId, db: Database, user: CurrentUser):
    return service.get_task(db, user.id, task_id)


@router.post(
    "/material-organizations/{taskId}/retry", status_code=202, response_model=OrganizationStatus,
    operation_id="retryOrganization", dependencies=origin_required,
)
def retry_organization(
    task_id: TaskId, response: Response, db: Database, user: CurrentUser, key: IdempotencyKey,
):
    task = service.retry_task(db, user.id, task_id, key)
    response.headers["Location"] = f"/api/v1/material-organizations/{task.id}"
    return task


@router.get("/articles", response_model=Page[ArticleSummary], operation_id="listArticles")
def list_articles(
    db: Database, user: CurrentUser, cursor: Cursor = None, limit: PageLimit = 20, q: Search = None,
):
    return service.list_articles(db, user.id, limit, cursor, q)


@router.post(
    "/articles/batch-delete", response_model=ArticleDeletionResult,
    operation_id="deleteArticles", dependencies=origin_required,
)
def delete_articles(payload: ArticleDeletion, db: Database, user: CurrentUser, key: IdempotencyKey):
    return service.delete_articles(db, user.id, payload, key)


@router.get("/articles/{articleId}", response_model=ArticleDetail, operation_id="getArticle")
def get_article(article_id: ArticleId, response: Response, db: Database, user: CurrentUser):
    article = service.get_article(db, user.id, article_id)
    response.headers["ETag"] = service.article_etag(article.current_version_id)
    return article


@router.patch(
    "/articles/{articleId}", response_model=ArticleDetail,
    operation_id="updateArticle", dependencies=origin_required,
    responses={412: {"description": "文章已有更新版本"}, 428: {"description": "保存前须提供 ETag"}},
)
def update_article(
    article_id: ArticleId, payload: ArticlePatch, response: Response, db: Database,
    user: CurrentUser, if_match: IfMatch = None,
):
    article = service.update_article(db, user.id, article_id, payload, if_match)
    response.headers["ETag"] = service.article_etag(article.current_version_id)
    return article


@router.delete(
    "/articles/{articleId}", status_code=204, operation_id="deleteArticle", dependencies=origin_required,
)
def delete_article(article_id: ArticleId, db: Database, user: CurrentUser):
    service.delete_article(db, user.id, article_id)


@router.get(
    "/articles/{articleId}/versions",
    response_model=Page[ArticleVersionSummary], operation_id="listArticleVersions",
)
def list_article_versions(
    article_id: ArticleId, db: Database, user: CurrentUser, cursor: Cursor = None, limit: PageLimit = 20,
):
    return service.list_versions(db, user.id, article_id, limit, cursor)


@router.get(
    "/articles/{articleId}/versions/{articleVersionId}",
    response_model=ArticleVersionDetail, operation_id="getArticleVersion",
)
def get_article_version(article_id: ArticleId, version_id: VersionId, db: Database, user: CurrentUser):
    return service.get_version(db, user.id, article_id, version_id)


@router.post(
    "/articles/{articleId}/imports", status_code=202, response_model=DocumentSubmission,
    operation_id="importArticleVersion", dependencies=origin_required,
    responses={200: {"model": DocumentSubmission, "description": "复用已有导入"}},
)
def import_article(
    article_id: ArticleId, payload: ArticleImportRequest, response: Response, db: Database,
    user: CurrentUser, key: IdempotencyKey,
):
    status, result = imports.import_article(db, user.id, article_id, payload, key)
    response.status_code = status
    response.headers["Location"] = f"/api/v1/documents/jobs/{result.job_id}"
    return result
