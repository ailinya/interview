from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.pagination import paginate
from app.core.errors import resource_not_found
from app.modules.documents.models import Document, DocumentChunk, DocumentVersion
from app.modules.jobs.models import Job
from app.modules.knowledge_base.models import KnowledgeBase


INDEX_JOB_KINDS = ("document_ingest", "document_reindex")


def owned_document(
    db: Session, owner_id: UUID, document_id: UUID, *, lock: bool = False
) -> Document:
    query = (
        select(Document)
        .join(KnowledgeBase, Document.knowledge_base_id == KnowledgeBase.id)
        .where(Document.id == document_id, KnowledgeBase.owner_id == owner_id)
    )
    if lock:
        query = query.with_for_update(of=Document).execution_options(
            populate_existing=True
        )
    document = db.scalar(query)
    if document is None:
        raise resource_not_found()
    return document


def owned_job(db: Session, owner_id: UUID, job_id: UUID, *, lock: bool = False) -> Job:
    query = select(Job).where(
        Job.id == job_id, Job.owner_id == owner_id, Job.kind.in_(INDEX_JOB_KINDS)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    job = db.scalar(query)
    if job is None:
        raise resource_not_found()
    return job


def preview_chunks(db: Session, document: Document, limit: int) -> list[str]:
    if document.published_version_id is None:
        return []
    return list(
        db.scalars(
            select(DocumentChunk.content)
            .where(
                DocumentChunk.document_id == document.id,
                DocumentChunk.document_version_id == document.published_version_id,
            )
            .order_by(DocumentChunk.chunk_index)
            .limit(limit)
        )
    )


def published_citation_chunk(
    db: Session, document: Document, version_id: UUID, chunk_id: UUID
) -> DocumentChunk:
    if document.published_version_id != version_id:
        raise resource_not_found()
    chunk = db.scalar(
        select(DocumentChunk).where(
            DocumentChunk.id == chunk_id,
            DocumentChunk.document_id == document.id,
            DocumentChunk.document_version_id == version_id,
        )
    )
    if chunk is None:
        raise resource_not_found()
    return chunk


def citation_context(
    db: Session, chunk: DocumentChunk, *, same_page: bool
) -> tuple[list[DocumentChunk], bool]:
    scope = (
        DocumentChunk.document_id == chunk.document_id,
        DocumentChunk.document_version_id == chunk.document_version_id,
    )
    query = select(DocumentChunk).where(
        *scope, DocumentChunk.chunk_index.between(chunk.chunk_index - 2, chunk.chunk_index + 2)
    )
    if same_page and chunk.page_number is not None:
        query = query.where(DocumentChunk.page_number == chunk.page_number)
    chunks = list(db.scalars(query.order_by(DocumentChunk.chunk_index)))
    truncated = bool(db.scalar(
        select(DocumentChunk.id).where(
            *scope, or_(
                DocumentChunk.chunk_index < chunks[0].chunk_index,
                DocumentChunk.chunk_index > chunks[-1].chunk_index,
            )
        ).limit(1)
    ))
    return chunks, truncated


def list_jobs(
    db: Session,
    owner_id: UUID,
    document_id: UUID | None,
    status: str | None,
    limit: int,
    cursor: str | None,
):
    query = select(Job).where(Job.owner_id == owner_id, Job.kind.in_(INDEX_JOB_KINDS))
    if document_id is not None:
        query = query.where(Job.payload["document_id"].as_string() == str(document_id))
    if status is not None:
        query = query.where(Job.status == status)
    return paginate(
        db,
        query,
        Job,
        Job.created_at,
        limit=limit,
        cursor=cursor,
        scope=("document_jobs", owner_id, document_id, status),
        descending=True,
    )


def version_ids(db: Session, document_id: UUID) -> list[str]:
    return [
        str(version_id)
        for version_id in db.scalars(
            select(DocumentVersion.id).where(DocumentVersion.document_id == document_id)
        )
    ]
