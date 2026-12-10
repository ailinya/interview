from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infrastructure.storage import rustfs
from app.modules.documents.parsers.chunks import Section
from app.modules.documents.parsers.mineru import parse_document
from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, worker_engine
from app.modules.recruitment.models import Candidate
from app.modules.recruitment.service import RESUME_CLEANUP_KIND, RESUME_PARSE_KIND


class _TableText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs):
        if tag == "br":
            self.parts.append(" ")

    def handle_endtag(self, tag: str):
        if tag in {"td", "th"}:
            self.parts.append(" ")
        elif tag == "tr":
            self.parts.append("\n")

    def handle_data(self, data: str):
        self.parts.append(data)


def _section_text(section: Section) -> str:
    text = section.text.replace("\0", "")
    if section.source_metadata.get("blockType") == "table":
        parser = _TableText()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    return text.strip()


def _section_blocks(section: Section, text: str) -> list[dict]:
    kind = section.source_metadata.get("blockType")
    if kind == "list":
        return [{"kind": "list_item", "text": item.strip()} for item in text.splitlines() if item.strip()]
    if kind in {"doc_title", "paragraph_title"}:
        return [{"kind": "heading", "text": text}]
    return [{"kind": "paragraph", "text": text}]


def process_resume_parse(job_id: UUID, attempt: int) -> None:
    engine = worker_engine()
    with Session(engine) as db, db.begin():
        job = db.get(Job, job_id, with_for_update=True)
        if job is None or job.kind != RESUME_PARSE_KIND or job.attempt != attempt or job.status != "running":
            return
        if job.result_ref is not None:
            return
        candidate_id = UUID(job.payload["candidate_id"])
        candidate = db.scalar(select(Candidate).where(
            Candidate.id == candidate_id, Candidate.owner_id == job.owner_id, Candidate.parse_job_id == job.id,
        ))
        if candidate is None:
            raise JobError("RELATED_RESOURCE_NOT_FOUND", "找不到候选人简历", retryable=False)
        object_key, extension = candidate.object_key, Path(candidate.file_name).suffix.lower()
        job.stage, job.progress = "parse_resume", 10

    with TemporaryDirectory(prefix="zhiyu-resume-") as directory:
        path = Path(directory) / f"resume{extension}"
        try:
            rustfs.download_object(object_key, path)
        except rustfs.StorageUnavailable as error:
            raise JobError("OBJECT_DOWNLOAD_FAILED", "暂时无法读取原简历") from error
        sections = parse_document(path)
    paragraphs = []
    blocks = []
    for section in sections:
        paragraph = _section_text(section)
        if paragraph:
            paragraphs.append(paragraph)
            blocks.extend(_section_blocks(section, paragraph))
    if not paragraphs:
        raise JobError("NO_PARSED_CONTENT", "未从简历中提取到正文", retryable=False)

    with Session(engine) as db, db.begin():
        job = db.get(Job, job_id, with_for_update=True)
        if job is None or job.attempt != attempt or job.status != "running" or job.result_ref is not None:
            return
        candidate = db.get(Candidate, candidate_id)
        if candidate is None:
            raise JobError("RELATED_RESOURCE_NOT_FOUND", "找不到候选人简历", retryable=False)
        candidate.resume_text = "\n\n".join(paragraphs)
        candidate.resume_blocks = blocks
        job.result_ref = str(candidate_id)
        job.stage = "resume_saved"


def process_resume_cleanup(job_id: UUID, attempt: int) -> None:
    with Session(worker_engine()) as db:
        job = db.get(Job, job_id)
        if job is None or job.kind != RESUME_CLEANUP_KIND or job.attempt != attempt or job.status != "running":
            return
        object_key = job.payload["object_key"]
    try:
        rustfs.remove_object(object_key)
    except rustfs.StorageUnavailable as error:
        raise JobError("RESUME_CLEANUP_FAILED", "暂时无法清理简历文件") from error
