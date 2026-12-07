from datetime import datetime, timezone
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ai.models.qwen import embed, embedding_dimensions, extract_video
from app.infrastructure.search import elasticsearch
from app.infrastructure.storage import rustfs
from app.modules.documents.models import Document, DocumentChunk, DocumentVersion
from app.modules.documents.parsers.chunks import Section, split_sections
from app.modules.documents.parsers.markdown import parse_markdown
from app.modules.documents.parsers.mineru import parse_document
from app.modules.documents.parsers.text import parse_text
from app.modules.documents.service import _cleanup
from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, dispatch_job, worker_engine


logger = logging.getLogger(__name__)


class ObsoleteIndexJob(Exception):
    """The document or current processing attempt changed during an external operation."""


def _current(db: Session, job_id: UUID, attempt: int):
    original_job = db.get(Job, job_id)
    if original_job is None:
        raise ObsoleteIndexJob
    document = db.get(
        Document, UUID(original_job.payload["document_id"]), with_for_update=True
    )
    job = db.get(Job, job_id, with_for_update=True, populate_existing=True)
    if (
        document is None
        or job is None
        or document.latest_job_id != job_id
        or job.status != "running"
        or job.attempt != attempt
    ):
        if job is not None and job.attempt == attempt and job.status == "running":
            job.status = "cancelled"
            job.finished_at = datetime.now(timezone.utc)
            db.commit()
        raise ObsoleteIndexJob
    version = db.get(DocumentVersion, UUID(job.payload["version_id"]))
    if version is None:
        raise JobError("INVALID_VERSION", "关联的文档版本不存在", retryable=False)
    return document, version, job


def _advance(job: Job, stage: str, progress: int) -> None:
    job.stage = stage
    job.progress = progress


def _parse_document(object_key: str, filename: str, kind: str) -> list[Section]:
    with TemporaryDirectory(prefix="zhiyu-ingest-") as directory:
        path = Path(directory) / ("input" + Path(filename).suffix.lower())
        try:
            rustfs.download_object(object_key, path)
        except rustfs.StorageUnavailable as exc:
            raise JobError("OBJECT_DOWNLOAD_FAILED", "暂时无法读取原文件") from exc
        if kind == "markdown":
            try:
                return parse_markdown(path)
            except UnicodeDecodeError as exc:
                raise JobError(
                    "MARKDOWN_ENCODING_INVALID",
                    "Markdown 文件必须使用 UTF-8",
                    retryable=False,
                ) from exc
        if kind == "text":
            try:
                return parse_text(path)
            except (UnicodeDecodeError, ValueError) as exc:
                raise JobError(
                    "DOCUMENT_PARSE_INVALID", "TXT 文件必须是 UTF-8 纯文本",
                    retryable=False,
                ) from exc
        if kind == "video":
            return [Section.model_validate(item) for item in extract_video(path)]
        return parse_document(path)


def _parse(engine, job_id: UUID, attempt: int) -> None:
    with Session(engine) as db, db.begin():
        document, _, job = _current(db, job_id, attempt)
        if not document.object_key:
            raise JobError("MISSING_ORIGINAL_FILE", "找不到原文件", retryable=False)
        object_key, filename, kind = (
            document.object_key,
            document.original_filename,
            document.kind,
        )
        _advance(job, "parse", 5)

    sections = _parse_document(object_key, filename, kind)
    if not sections:
        raise JobError("NO_PARSED_CONTENT", "未从文件中提取到正文", retryable=False)
    with Session(engine) as db, db.begin():
        _, version, job = _current(db, job_id, attempt)
        version.parsed_sections = [section.model_dump() for section in sections]
        _advance(job, "chunk", 25)


def _chunk(engine, job_id: UUID, attempt: int) -> None:
    with Session(engine) as db, db.begin():
        document, version, job = _current(db, job_id, attempt)
        sections = split_sections(
            [Section.model_validate(item) for item in version.parsed_sections or []]
        )
        if not sections:
            raise JobError(
                "NO_PARSED_CONTENT", "未从文件中提取到可索引的正文", retryable=False
            )
        metadata = {"kind": document.kind, "source": document.source}
        if document.source == "article_import":
            from app.modules.organization.imports import document_provenance

            metadata.update(document_provenance(db, document.id))
        db.add_all(
            DocumentChunk(
                document_id=document.id,
                document_version_id=version.id,
                knowledge_base_id=document.knowledge_base_id,
                chunk_index=index,
                content=section.text,
                page_number=section.page_number,
                heading_path=section.heading_path,
                start_ms=section.start_ms,
                end_ms=section.end_ms,
                source_metadata={**metadata, **section.source_metadata},
            )
            for index, section in enumerate(sections)
        )
        version.parsed_sections = None
        _advance(job, "embed", 40)


def _embed(engine, job_id: UUID, attempt: int) -> None:
    while True:
        with Session(engine) as db, db.begin():
            _, version, job = _current(db, job_id, attempt)
            batch = [
                (chunk.id, chunk.content, chunk.heading_path)
                for chunk in db.scalars(
                    select(DocumentChunk)
                    .where(
                        DocumentChunk.document_version_id == version.id,
                        DocumentChunk.embedding.is_(None),
                    )
                    .order_by(DocumentChunk.chunk_index)
                    .limit(10)
                )
            ]
            if not batch:
                _advance(job, "vector_index", 65)
                return

        texts = [
            "\n".join([*headings, content]) if headings else content
            for _, content, headings in batch
        ]
        vectors = embed(texts)
        if len(vectors) != len(batch):
            raise JobError("EMBEDDING_INVALID", "向量数量与分块不一致")
        with Session(engine) as db, db.begin():
            _current(db, job_id, attempt)
            for (chunk_id, _, _), vector in zip(batch, vectors, strict=True):
                chunk = db.get(DocumentChunk, chunk_id)
                chunk.embedding = vector


def _verify_vectors(engine, job_id: UUID, attempt: int) -> None:
    with Session(engine) as db, db.begin():
        _, version, job = _current(db, job_id, attempt)
        valid, total = db.execute(
            select(
                func.count().filter(
                    (
                        func.vector_dims(DocumentChunk.embedding)
                        == embedding_dimensions()
                    )
                    & (func.vector_norm(DocumentChunk.embedding) > 0)
                ),
                func.count(),
            ).where(DocumentChunk.document_version_id == version.id)
        ).one()
        if not valid or valid != total:
            raise JobError("VECTOR_INDEX_INCOMPLETE", "版本的向量索引不完整")
        sample = db.scalar(
            select(DocumentChunk.embedding)
            .where(DocumentChunk.document_version_id == version.id)
            .limit(1)
        )
        match = db.scalar(
            select(DocumentChunk.id)
            .where(DocumentChunk.document_version_id == version.id)
            .order_by(DocumentChunk.embedding.cosine_distance(sample))
            .limit(1)
        )
        if match is None:
            raise JobError("VECTOR_INDEX_UNAVAILABLE", "暂时无法从向量索引读取新版本")
        _advance(job, "text_index", 76)


def _write_text_index(engine, job_id: UUID, attempt: int) -> None:
    # Order external writes before deletion can queue cleanup.
    with Session(engine) as db, db.begin():
        _, version, job = _current(db, job_id, attempt)
        chunks = list(
            db.scalars(
                select(DocumentChunk)
                .where(DocumentChunk.document_version_id == version.id)
                .order_by(DocumentChunk.chunk_index)
            )
        )
        try:
            elasticsearch.index_chunks(version.id, chunks)
        except elasticsearch.TextIndexUnavailable as exc:
            raise JobError(
                "TEXT_INDEX_UNAVAILABLE", "全文索引暂不可用，可重试本次索引"
            ) from exc
        _advance(job, "publish", 95)


def _publish(engine, job_id: UUID, attempt: int) -> None:
    cleanup_id = None
    with Session(engine) as db, db.begin():
        document, version, job = _current(db, job_id, attempt)
        previous = document.published_version_id
        if previous is not None and previous != version.id:
            cleanup_id = _cleanup(
                db, job.owner_id, document.id, [str(previous)], None
            ).id
        document.published_version_id = version.id
        document.processing_status = "ready"
        version.published_at = version.published_at or datetime.now(timezone.utc)
        job.progress = 100
    if cleanup_id is not None:
        dispatch_job(cleanup_id)


def _perform_cleanup(engine, job_id: UUID) -> None:
    with Session(engine) as db:
        payload = db.get(Job, job_id).payload
    versions = payload["version_ids"]
    try:
        elasticsearch.remove_versions(versions)
        if payload["object_key"]:
            rustfs.remove_object(payload["object_key"])
    except (elasticsearch.TextIndexUnavailable, rustfs.StorageUnavailable) as exc:
        raise JobError("DOCUMENT_CLEANUP_FAILED", "暂时无法清理旧索引或原文件") from exc

    if versions:
        with Session(engine) as db, db.begin():
            db.execute(
                update(DocumentChunk)
                .where(
                    DocumentChunk.document_version_id.in_(
                        [UUID(value) for value in versions]
                    )
                )
                .values(embedding=None)
            )


STAGES = {
    "queued": _parse,
    "parse": _parse,
    "chunk": _chunk,
    "embed": _embed,
    "vector_index": _verify_vectors,
    "text_index": _write_text_index,
    "publish": _publish,
}


def run_ingestion(job_id: UUID, attempt: int) -> None:
    engine = worker_engine()
    with Session(engine) as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        kind = job.kind
    if kind == "document_cleanup":
        _perform_cleanup(engine, job_id)
        return

    try:
        while True:
            with Session(engine) as db, db.begin():
                document, _, job = _current(db, job_id, attempt)
                stage = job.stage
                if document.processing_status != "ready":
                    document.processing_status = "running"
            STAGES[stage](engine, job_id, attempt)
            if stage == "publish":
                return
    except ObsoleteIndexJob:
        return
    except Exception:
        try:
            with Session(engine) as db, db.begin():
                document, version, _ = _current(db, job_id, attempt)
                if document.published_version_id != version.id:
                    document.processing_status = "failed"
        except ObsoleteIndexJob:
            return
        except Exception:
            logger.error("document_status_update_failed job_id=%s", job_id)
        raise
