from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Header, Path, Query, Response, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.dependencies import CurrentUser, Database
from app.api.idempotency import IdempotencyKey
from app.api.pagination import Cursor, Page, PageLimit
from app.api.schemas import RequestModel
from app.api.v1.knowledge_bases import prevent_private_cache
from app.core.errors import Problem, validation_problem
from app.core.security import require_same_origin
from app.modules.documents import repository, service
from app.modules.documents.preview import build_citation_preview
from app.modules.documents.schemas import (
    CitationTextPreview,
    CitationUrlPreview,
    DocumentJobResponse,
    DocumentSubmission,
    DocumentTextPreview,
    DocumentUrl,
    JobStatus,
)
from app.modules.knowledge_base.schemas import DocumentResponse


router = APIRouter(
    prefix="/documents",
    tags=["文档与上传任务"],
    dependencies=[Depends(prevent_private_cache)],
)
origin_required = [Depends(require_same_origin)]
DocumentId = Annotated[UUID, Path(alias="documentId")]
JobId = Annotated[UUID, Path(alias="jobId")]


class DocumentUpload(RequestModel):
    knowledge_base_id: UUID
    folder_id: UUID | None = None
    file: UploadFile


def _locate_job(response: Response, job_id: UUID) -> None:
    response.headers["Location"] = f"/api/v1/documents/jobs/{job_id}"


@router.post(
    "",
    status_code=202,
    response_model=DocumentSubmission,
    operation_id="uploadDocument",
    dependencies=origin_required,
)
def upload_document(
    payload: Annotated[DocumentUpload, Form(media_type="multipart/form-data")],
    response: Response,
    db: Database,
    user: CurrentUser,
    key: IdempotencyKey,
):
    result = service.upload(
        db,
        user.id,
        payload.knowledge_base_id,
        payload.folder_id,
        key,
        payload.file.file,
        payload.file.filename or "",
    )
    _locate_job(response, result.job_id)
    return result


@router.get(
    "/jobs", response_model=Page[DocumentJobResponse], operation_id="listDocumentJobs"
)
def list_document_jobs(
    db: Database,
    user: CurrentUser,
    cursor: Cursor = None,
    limit: PageLimit = 20,
    document_id: Annotated[UUID | None, Query(alias="documentId")] = None,
    status: JobStatus | None = None,
):
    if document_id is not None:
        try:
            repository.owned_document(db, user.id, document_id)
        except Problem as error:
            if error.status == 404:
                raise Problem(
                    404, "RELATED_RESOURCE_NOT_FOUND", "关联资源不存在或不可见"
                ) from None
            raise
    page = repository.list_jobs(db, user.id, document_id, status, limit, cursor)
    return {
        "items": [DocumentJobResponse.from_job(job) for job in page["items"]],
        "next_cursor": page["next_cursor"],
    }


@router.get(
    "/jobs/{jobId}", response_model=DocumentJobResponse, operation_id="getDocumentJob"
)
def get_document_job(job_id: JobId, db: Database, user: CurrentUser):
    return DocumentJobResponse.from_job(repository.owned_job(db, user.id, job_id))


@router.post(
    "/jobs/{jobId}/retry",
    response_model=DocumentJobResponse,
    status_code=202,
    operation_id="retryDocumentJob",
    dependencies=origin_required,
)
def retry_document_job(
    job_id: JobId,
    response: Response,
    db: Database,
    user: CurrentUser,
    key: IdempotencyKey,
):
    result = service.retry_job(db, user.id, job_id, key)
    _locate_job(response, job_id)
    return result


@router.get(
    "/{documentId}", response_model=DocumentResponse, operation_id="getDocument"
)
def get_document(document_id: DocumentId, db: Database, user: CurrentUser):
    return repository.owned_document(db, user.id, document_id)


@router.get(
    "/{documentId}/content",
    status_code=303,
    response_class=RedirectResponse,
    responses={200: {"model": DocumentUrl}},
    operation_id="openDocumentContent",
)
def open_document_content(
    document_id: DocumentId,
    db: Database,
    user: CurrentUser,
    disposition: Literal["inline", "attachment"] = "inline",
    accept: Annotated[str | None, Header()] = None,
):
    document = repository.owned_document(db, user.id, document_id)
    url = service.content_url(document, disposition)
    headers = {"Cache-Control": "private, no-store", "Vary": "Accept"}
    if accept and any(
        entry.partition(";")[0].strip().lower() == "application/json"
        for entry in accept.split(",")
    ):
        return JSONResponse({"url": url}, headers=headers)
    return RedirectResponse(url, status_code=303, headers=headers)


@router.get(
    "/{documentId}/preview",
    response_model=CitationUrlPreview | CitationTextPreview | DocumentUrl | DocumentTextPreview,
    response_model_exclude_none=True,
    operation_id="previewDocument",
)
def preview_document(
    document_id: DocumentId,
    db: Database,
    user: CurrentUser,
    document_version_id: Annotated[UUID | None, Query(alias="documentVersionId")] = None,
    chunk_id: Annotated[UUID | None, Query(alias="chunkId")] = None,
):
    if (document_version_id is None) != (chunk_id is None):
        field = "documentVersionId" if document_version_id is None else "chunkId"
        raise validation_problem(
            [{"location": "query", "field": field, "message": "必须同时提供文档版本和引用分块"}]
        )
    document = repository.owned_document(db, user.id, document_id, lock=chunk_id is not None)
    if document_version_id is not None and chunk_id is not None:
        return build_citation_preview(db, document, document_version_id, chunk_id)
    if document.kind not in {"word", "powerpoint"}:
        return DocumentUrl(url=service.content_url(document, "inline"))

    limit = 100
    chunks = repository.preview_chunks(db, document, limit + 1)
    if not chunks:
        raise Problem(409, "INVALID_STATE", "正文暂不可预览，可以下载原文件")
    return DocumentTextPreview(
        text="\n\n".join(chunks[:limit]), truncated=len(chunks) > limit
    )


@router.get(
    "/{documentId}/download",
    response_model=DocumentUrl,
    operation_id="downloadDocument",
)
def download_document(document_id: DocumentId, db: Database, user: CurrentUser):
    document = repository.owned_document(db, user.id, document_id)
    return DocumentUrl(url=service.content_url(document, "attachment"))


@router.post(
    "/{documentId}/reindex",
    status_code=202,
    response_model=DocumentSubmission,
    operation_id="reindexDocument",
    dependencies=origin_required,
)
def reindex_document(
    document_id: DocumentId,
    response: Response,
    db: Database,
    user: CurrentUser,
    key: IdempotencyKey,
):
    result = service.reindex(db, user.id, document_id, key)
    _locate_job(response, result.job_id)
    return result


@router.delete(
    "/{documentId}",
    status_code=204,
    operation_id="deleteDocument",
    dependencies=origin_required,
)
def delete_document(document_id: DocumentId, db: Database, user: CurrentUser):
    service.delete(db, user.id, document_id)
