from collections import defaultdict
import logging
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.models.qwen import embed, rerank
from app.core.errors import resource_not_found
from app.modules.documents.models import Document
from app.modules.jobs.service import JobError, worker_engine
from app.modules.knowledge_base.models import Folder, KnowledgeBase

logger = logging.getLogger(__name__)


def _scope_path(db: Session, owner_id: UUID, scope: dict):
    target_type = scope["type"]
    if target_type == "knowledge_base":
        target = KnowledgeBase
        target_id = UUID(str(scope["knowledgeBaseId"]))
        stmt = select(KnowledgeBase.id).where(KnowledgeBase.owner_id == owner_id)
    elif target_type in {"folder", "document"}:
        target = Folder if target_type == "folder" else Document
        target_id = UUID(str(scope["folderId" if target_type == "folder" else "documentId"]))
        stmt = (
            select(KnowledgeBase.id).join(target, target.knowledge_base_id == KnowledgeBase.id)
            .where(KnowledgeBase.owner_id == owner_id)
        )
    else:
        raise resource_not_found()
    base_id = db.scalar(stmt.where(target.id == target_id))
    if base_id is None:
        raise resource_not_found()
    return target_type, target_id, base_id


def validate_scope(db: Session, owner_id: UUID, scope: dict) -> None:
    _scope_path(db, owner_id, scope)


def _published_documents(db: Session, owner_id: UUID, scope: dict):
    target_type, target_id, base_id = _scope_path(db, owner_id, scope)
    statement = select(Document).where(
        Document.knowledge_base_id == base_id, Document.published_version_id.is_not(None)
    )
    if target_type == "document":
        statement = statement.where(Document.id == target_id)
    if target_type == "folder":
        descendants = select(Folder.id).where(
            Folder.knowledge_base_id == base_id, Folder.id == target_id
        ).cte(recursive=True)
        descendants = descendants.union_all(
            select(Folder.id).join(descendants, Folder.parent_folder_id == descendants.c.id)
            .where(Folder.knowledge_base_id == base_id)
        )
        statement = statement.where(Document.folder_id.in_(select(descendants.c.id)))
    return statement


def _authorized_chunks(db, owner_id, scope, ordered_ids):
    from app.modules.documents.models import DocumentChunk

    allowed = _published_documents(db, owner_id, scope).subquery()
    rows = db.execute(
        select(DocumentChunk, allowed.c.name, allowed.c.kind)
        .join(allowed, DocumentChunk.document_id == allowed.c.id)
        .where(DocumentChunk.document_version_id == allowed.c.published_version_id,
               DocumentChunk.id.in_(ordered_ids))
    )
    by_id = {row[0].id: row for row in rows}
    return [by_id[chunk_id] for chunk_id in ordered_ids if chunk_id in by_id]


def _citation(chunk, title, kind):
    record = {
        "id": str(uuid4()), "title": title, "excerpt": chunk.content[:4000],
        "documentId": str(chunk.document_id), "documentVersionId": str(chunk.document_version_id),
        "chunkId": str(chunk.id),
    }
    if kind == "video" and chunk.start_ms is not None and chunk.end_ms is not None:
        return {**record, "sourceType": "video", "startMs": chunk.start_ms, "endMs": chunk.end_ms}
    return {
        **record, "sourceType": "document", "pageNumber": chunk.page_number,
        "headingPath": chunk.heading_path,
    }


def current_evidence_ids(db, owner_id, scope, references, *, lock=False):
    from app.modules.documents.models import DocumentChunk

    if not references:
        return set()
    allowed = _published_documents(db, owner_id, scope).subquery()
    query = (
        select(DocumentChunk.id, DocumentChunk.document_version_id)
        .join(Document, Document.id == DocumentChunk.document_id)
        .join(allowed, allowed.c.id == Document.id)
        .where(
            DocumentChunk.id.in_([UUID(ref["chunkId"]) for ref in references]),
            DocumentChunk.document_version_id == Document.published_version_id,
        )
    )
    if lock:
        query = query.order_by(Document.id).with_for_update(read=True, of=Document)
    current = {str(chunk): str(version) for chunk, version in db.execute(query)}
    return {
        ref["chunkId"] for ref in references
        if current.get(ref["chunkId"]) == ref["documentVersionId"]
    }


def filter_current_evidence(owner_id, scope, evidence):
    references = [item for item in evidence if "chunkId" in item]
    if not references:
        return evidence
    with Session(worker_engine()) as db:
        active = current_evidence_ids(db, owner_id, scope, references)
    return [item for item in evidence if "chunkId" not in item or item["chunkId"] in active]


def knowledge_search(owner_id: UUID, scope: dict, query: str) -> list[dict]:
    from app.infrastructure.search.elasticsearch import TextIndexUnavailable, search_chunks
    from app.modules.documents.models import DocumentChunk

    with Session(worker_engine()) as db:
        allowed = _published_documents(db, owner_id, scope).subquery()
        versions = list(db.scalars(select(allowed.c.published_version_id)))
        if not versions:
            return []
    vector = embed([query[:8000]])[0]
    limit = 24
    text_failed = False
    try:
        text_ids = search_chunks(query, version_ids=versions, limit=limit)
    except TextIndexUnavailable:
        logger.warning("Knowledge text search unavailable scope_type=%s", scope["type"])
        text_ids = []
        text_failed = True

    with Session(worker_engine()) as db:
        allowed = _published_documents(db, owner_id, scope).subquery()
        vector_ids = list(db.scalars(
            select(DocumentChunk.id)
            .join(allowed, DocumentChunk.document_id == allowed.c.id)
            .where(DocumentChunk.document_version_id == allowed.c.published_version_id,
                   DocumentChunk.embedding.is_not(None))
            .order_by(DocumentChunk.embedding.cosine_distance(vector), DocumentChunk.id)
            .limit(limit)
        ))

    def fuse(text_candidates):
        scores = defaultdict(float)
        for source_ids in (text_candidates, vector_ids):
            for rank, chunk_id in enumerate(source_ids, start=1):
                scores[chunk_id] += 1 / (60 + rank)
        fused = sorted(scores, key=lambda item: (-scores[item], item))
        with Session(worker_engine()) as db:
            return _authorized_chunks(db, owner_id, scope, fused)

    candidates = fuse(text_ids)
    if len(candidates) < 8 and len(text_ids) == limit:
        try:
            with Session(worker_engine()) as db:
                allowed = _published_documents(db, owner_id, scope).subquery()
                versions = list(db.scalars(select(allowed.c.published_version_id)))
            candidates = fuse(search_chunks(query, version_ids=versions, limit=limit * 2))
        except TextIndexUnavailable:
            logger.warning("Knowledge text refill unavailable scope_type=%s", scope["type"])
    if not candidates and text_failed:
        raise JobError("SEARCH_UNAVAILABLE", "全文索引暂不可用，向量检索未找到可用资料")
    if not candidates:
        return []
    candidate_ids = [chunk.id for chunk, _, _ in candidates]
    texts = [chunk.content[:4000] for chunk, _, _ in candidates]
    logger.info("Knowledge recall scope_type=%s bm25=%d vector=%d rerank_input=%d",
                scope["type"], len(text_ids), len(vector_ids), len(texts))

    ordered = [candidate_ids[index] for index in rerank(query[:2000], texts, min(8, len(texts)))]
    with Session(worker_engine()) as db:
        return [_citation(*row) for row in _authorized_chunks(db, owner_id, scope, ordered)]
