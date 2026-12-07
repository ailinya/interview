from datetime import datetime, timezone
from io import BytesIO
import re
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.idempotency import find_replay, request_fingerprint, save_replay
from app.core.config import get_settings
from app.core.errors import Problem, database_unavailable, validation_problem
from app.infrastructure.storage import rustfs
from app.modules.documents import service as documents
from app.modules.documents.models import Document
from app.modules.documents.schemas import DocumentSubmission
from app.modules.documents.uploads import validate_upload
from app.modules.jobs.service import dispatch_job
from app.modules.knowledge_base.service import get_base, get_folder
from app.modules.organization import service
from app.modules.organization.models import Article, ArticleImport, ArticleVersion
from app.modules.organization.schemas import ArticleImportRequest


INVALID_FILENAME_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _original_filename(title: str) -> str:
    clean = INVALID_FILENAME_CHARACTERS.sub("_", title).strip(" .")
    return f"{clean or 'article'}.md"


def import_article(
    db: Session, owner_id: UUID, article_id: UUID, payload: ArticleImportRequest, key: str,
) -> tuple[int, DocumentSubmission]:
    operation, resource = "importArticleVersion", str(article_id)
    fingerprint = request_fingerprint(payload.model_dump(mode="json"))
    replay = find_replay(db, owner_id, operation, resource, key, fingerprint)
    # Lock the article through commit, including imports to a root directory.
    service.owned_article(db, owner_id, article_id, lock=True)
    version = service.article_version(db, article_id, payload.article_version_id)
    if version is None:
        raise service.related_not_found()
    base_id, folder_id = payload.knowledge_base_id, payload.folder_id
    try:
        get_base(db, owner_id, base_id, lock=True)
    except Problem as error:
        if error.status == 404:
            raise service.related_not_found() from None
        raise
    if folder_id is not None:
        get_folder(db, base_id, folder_id, related=True, lock=True)
    if replay is not None:
        return replay["status"], DocumentSubmission.model_validate(replay["submission"])

    record = db.scalar(select(ArticleImport).where(
        ArticleImport.article_version_id == version.id,
        ArticleImport.knowledge_base_id == base_id,
        ArticleImport.folder_id == folder_id,
    ))
    document = None
    if record and record.document_id:
        document = db.get(Document, record.document_id, with_for_update=True, populate_existing=True)
    if document and document.latest_job_id:
        result = DocumentSubmission(document_id=document.id, job_id=document.latest_job_id)
        save_replay(
            db, owner_id, operation, resource, key, fingerprint,
            {"status": 200, "submission": result.model_dump(mode="json")},
        )
        db.commit()
        return 200, result

    data = version.markdown.encode("utf-8")
    max_bytes = get_settings().document_max_bytes
    if not version.markdown.strip() or len(data) > max_bytes:
        raise validation_problem([{
            "location": "body", "field": "articleVersionId", "message": "所选版本没有可导入的正文或超过文件大小上限",
        }])

    stream = BytesIO(data)
    metadata = validate_upload(stream, _original_filename(version.title), max_bytes=max_bytes)
    document_id = uuid4()
    object_key = documents.original_object_key(owner_id, document_id)
    try:
        result = documents.stage_original_document(
            db, owner_id, base_id, folder_id, document_id, metadata, stream, source="article_import",
        )
        if record is None:
            db.add(ArticleImport(
                article_version_id=version.id, knowledge_base_id=base_id,
                folder_id=folder_id, document_id=document_id,
            ))
        else:
            record.document_id = document_id
            record.created_at = datetime.now(timezone.utc)
        save_replay(
            db, owner_id, operation, resource, key, fingerprint,
            {"status": 202, "submission": result.model_dump(mode="json")},
        )
        db.commit()
    except Exception as error:
        db.rollback()
        documents.compensate_original_document(db, owner_id, document_id, object_key)
        if isinstance(error, rustfs.StorageUnavailable):
            raise database_unavailable() from None
        raise
    dispatch_job(result.job_id)
    return 202, result


def document_provenance(db: Session, document_id: UUID) -> dict:
    row = db.execute(
        select(ArticleImport.article_version_id, Article.task_id)
        .join(ArticleVersion, ArticleVersion.id == ArticleImport.article_version_id)
        .join(Article, Article.id == ArticleVersion.article_id)
        .where(ArticleImport.document_id == document_id)
    ).one_or_none()
    if row is None:
        return {}
    return {
        "articleVersionId": str(row.article_version_id),
        "articleSources": [
            source.model_dump(mode="json", by_alias=True)
            for source in service.source_references(db, row.task_id)
        ],
    }
