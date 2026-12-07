from datetime import datetime, timezone
import logging
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.core.config import get_settings
from app.core.errors import Problem, database_unavailable, resource_not_found
from app.infrastructure.storage import rustfs
from app.modules.documents import repository
from app.modules.documents.models import Document, DocumentVersion
from app.modules.documents.schemas import DocumentJobResponse, DocumentSubmission
from app.modules.documents.uploads import UploadMetadata, validate_upload
from app.modules.jobs.models import Job
from app.modules.jobs.service import dispatch_job, enqueue, requeue
from app.modules.knowledge_base.service import get_base, get_folder


logger = logging.getLogger(__name__)


def _related_resource_not_found() -> Problem:
    return Problem(404, "RELATED_RESOURCE_NOT_FOUND", "关联资源不存在或当前账号不可见")


def _begin_index(db: Session, owner_id: UUID, document: Document, kind: str) -> Job:
    version = DocumentVersion(id=uuid4(), document_id=document.id)
    db.add(version)
    job = enqueue(
        db,
        owner_id=owner_id,
        kind=kind,
        payload={"document_id": str(document.id), "version_id": str(version.id)},
        stage="queued",
        result_ref=str(version.id),
    )
    document.latest_job_id = job.id
    document.processing_status = "pending"
    return job


def _cleanup(
    db: Session,
    owner_id: UUID,
    document_id: UUID,
    versions: list[str],
    object_key: str | None,
) -> Job:
    return enqueue(
        db,
        owner_id=owner_id,
        kind="document_cleanup",
        stage="queued",
        payload={
            "document_id": str(document_id),
            "version_ids": versions,
            "object_key": object_key,
        },
    )


def original_object_key(owner_id: UUID, document_id: UUID) -> str:
    return f"documents/{owner_id}/{document_id}"


def stage_original_document(
    db: Session,
    owner_id: UUID,
    base_id: UUID,
    folder_id: UUID | None,
    document_id: UUID,
    metadata: UploadMetadata,
    stream: BinaryIO,
    *,
    source: str,
) -> DocumentSubmission:
    object_key = original_object_key(owner_id, document_id)
    rustfs.store_object(object_key, stream, metadata.size, metadata.media_type)
    document = Document(
        id=document_id,
        knowledge_base_id=base_id,
        folder_id=folder_id,
        name=metadata.name,
        original_filename=metadata.name,
        kind=metadata.kind,
        media_type=metadata.media_type,
        size_bytes=metadata.size,
        source=source,
        object_key=object_key,
    )
    db.add(document)
    db.flush()
    job = _begin_index(db, owner_id, document, "document_ingest")
    return DocumentSubmission(document_id=document.id, job_id=job.id)


def compensate_original_document(
    db: Session, owner_id: UUID, document_id: UUID, object_key: str
) -> None:
    try:
        # Re-read after rollback so a lost commit acknowledgement cannot remove a valid object.
        if db.get(Document, document_id) is not None:
            return
        try:
            rustfs.remove_object(object_key)
        except rustfs.StorageUnavailable:
            cleanup_id = _cleanup(db, owner_id, document_id, [], object_key).id
            db.commit()
            dispatch_job(cleanup_id)
    except Exception:
        db.rollback()
        logger.warning("document_upload_cleanup_failed document_id=%s", document_id)


def upload(
    db: Session,
    owner_id: UUID,
    base_id: UUID,
    folder_id: UUID | None,
    key: str,
    stream: BinaryIO,
    filename: str,
) -> DocumentSubmission:
    try:
        get_base(db, owner_id, base_id)
    except Problem as error:
        if error.status == 404:
            raise _related_resource_not_found() from None
        raise
    if folder_id is not None:
        get_folder(db, base_id, folder_id, related=True)

    metadata = validate_upload(
        stream, filename, max_bytes=get_settings().document_max_bytes
    )
    fingerprint = request_fingerprint(
        {
            "knowledgeBaseId": str(base_id),
            "folderId": str(folder_id) if folder_id else None,
            "filename": metadata.name,
            "sha256": metadata.digest,
        }
    )
    replay = find_replay(db, owner_id, "uploadDocument", "", key, fingerprint)
    if replay is not None:
        return DocumentSubmission.model_validate(replay)

    # Serialize racing target deletion while creating the document and its first outbox message.
    try:
        get_base(db, owner_id, base_id, lock=True)
    except Problem as error:
        if error.status == 404:
            raise _related_resource_not_found() from None
        raise
    if folder_id is not None:
        get_folder(db, base_id, folder_id, related=True, lock=True)

    document_id = uuid4()
    object_key = original_object_key(owner_id, document_id)
    try:
        response = stage_original_document(
            db, owner_id, base_id, folder_id, document_id, metadata, stream, source="upload"
        )
        save_replay(
            db,
            owner_id,
            "uploadDocument",
            "",
            key,
            fingerprint,
            response.model_dump(mode="json"),
        )
        db.commit()
    except Exception as error:
        db.rollback()
        compensate_original_document(db, owner_id, document_id, object_key)
        if isinstance(error, rustfs.StorageUnavailable):
            raise database_unavailable() from None
        raise

    dispatch_job(response.job_id)
    return response


def content_url(document: Document, disposition: str) -> str:
    if not document.object_key:
        raise resource_not_found()
    try:
        return rustfs.sign_get(
            document.object_key,
            document.original_filename,
            document.media_type,
            disposition,
        )
    except rustfs.StorageUnavailable:
        raise database_unavailable() from None


def reindex(
    db: Session,
    owner_id: UUID,
    document_id: UUID,
    key: str,
) -> DocumentSubmission:
    resource = str(document_id)
    fingerprint = request_fingerprint({})
    replay = find_replay(db, owner_id, "reindexDocument", resource, key, fingerprint)
    document = repository.owned_document(db, owner_id, document_id, lock=True)
    if replay is not None:
        return DocumentSubmission.model_validate(replay)
    if document.object_key is None:
        raise Problem(409, "INVALID_STATE", "当前文档没有可处理的原文件")

    active_job = (
        db.get(Job, document.latest_job_id, populate_existing=True)
        if document.latest_job_id
        else None
    )
    obsolete_cleanup = None
    if active_job is None or active_job.status not in ("pending", "running"):
        # If a previous draft wrote one index and failed, clean it up after invalidating its job.
        if active_job is not None:
            draft = active_job.payload["version_id"]
            if draft != str(document.published_version_id):
                obsolete_cleanup = _cleanup(db, owner_id, document.id, [draft], None)
        job = _begin_index(db, owner_id, document, "document_reindex")
    else:
        job = active_job
    response = DocumentSubmission(document_id=document.id, job_id=job.id)
    save_replay(
        db,
        owner_id,
        "reindexDocument",
        resource,
        key,
        fingerprint,
        response.model_dump(mode="json"),
    )
    db.commit()
    if obsolete_cleanup is not None:
        dispatch_job(obsolete_cleanup.id)
    dispatch_job(job.id)
    return response


def retry_job(
    db: Session, owner_id: UUID, job_id: UUID, key: str
) -> DocumentJobResponse:
    resource = str(job_id)
    fingerprint = request_fingerprint({})
    replay = find_replay(db, owner_id, "retryDocumentJob", resource, key, fingerprint)
    known_job = repository.owned_job(db, owner_id, job_id)
    if replay is not None:
        return DocumentJobResponse.model_validate(replay)
    document_id = UUID(known_job.payload["document_id"])
    try:
        document = repository.owned_document(db, owner_id, document_id, lock=True)
    except Problem as error:
        if error.status == 404:
            raise Problem(409, "INVALID_STATE", "这个文档已删除，无法重试") from None
        raise
    job = repository.owned_job(db, owner_id, job_id, lock=True)
    if (
        document.latest_job_id != job.id
        or job.status != "failed"
        or not job.failure
        or not job.failure["retryable"]
    ):
        raise Problem(409, "INVALID_STATE", "当前索引任务无法重试")
    requeue(db, job)
    document.processing_status = "pending"
    db.flush()
    response = DocumentJobResponse.from_job(job)
    save_replay(
        db,
        owner_id,
        "retryDocumentJob",
        resource,
        key,
        fingerprint,
        response.model_dump(mode="json"),
    )
    db.commit()
    dispatch_job(job.id)
    return response


def delete(db: Session, owner_id: UUID, document_id: UUID) -> None:
    document = repository.owned_document(db, owner_id, document_id, lock=True)
    versions = repository.version_ids(db, document.id)
    cleanup_job = None
    if document.object_key or versions:
        cleanup_job = _cleanup(db, owner_id, document.id, versions, document.object_key)
    db.execute(
        update(Job)
        .where(
            Job.owner_id == owner_id,
            Job.kind.in_(repository.INDEX_JOB_KINDS),
            Job.payload["document_id"].as_string() == str(document.id),
            Job.status.in_(("pending", "running")),
        )
        .values(
            status="cancelled",
            finished_at=datetime.now(timezone.utc),
        )
    )
    db.delete(document)
    db.commit()
    if cleanup_job is not None:
        dispatch_job(cleanup_job.id)
