import asyncio
from io import BytesIO
import os
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from anyio import sleep
from botocore.exceptions import ClientError
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.infrastructure.search import elasticsearch
from app.infrastructure.storage import rustfs
from app.modules.documents import ingestion, service
from app.modules.documents.models import Document, DocumentChunk, DocumentVersion
from app.modules.jobs.models import Job
from app.modules.jobs.service import run_job
from app.main import app


ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def p1_documents(monkeypatch):
    test_url = os.environ.get("P1_DOCUMENT_TEST_DATABASE_URL")
    if not test_url:
        pytest.skip(
            "Set P1_DOCUMENT_TEST_DATABASE_URL and test RustFS/Elasticsearch settings"
        )
    schema = f"p1_docs_{uuid4().hex}"
    admin = create_engine(test_url)
    scoped_url = make_url(test_url).update_query_dict(
        {"options": f"-csearch_path={schema},public"}
    )
    engine = create_engine(scoped_url)
    with admin.begin() as connection:
        connection.execute(
            text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        )
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    monkeypatch.setenv("DATABASE_URL", scoped_url.render_as_string(hide_password=False))
    monkeypatch.setenv("SESSION_SECRET", "local-p1-document-tests-signing-key")
    monkeypatch.setenv("APP_ORIGIN", ORIGIN)
    monkeypatch.setenv("DOCUMENT_URL_TTL_SECONDS", "2")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "3")
    get_settings.cache_clear()
    try:
        config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
        config.attributes["version_table_schema"] = schema
        command.upgrade(config, "head")
        monkeypatch.setattr(service, "dispatch_job", lambda _: False)
        monkeypatch.setattr(ingestion, "dispatch_job", lambda _: False)
        yield engine
    finally:
        get_settings.cache_clear()
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


async def _account(client: httpx.AsyncClient, username: str) -> None:
    credentials = {"username": username, "password": "p1-document-test"}
    assert (await client.post("auth/register", json=credentials)).status_code == 201
    login = await client.post("auth/login", json=credentials)
    assert login.status_code == 200
    client.headers["Authorization"] = f"Bearer {login.json()['accessToken']}"


def _client():
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=ORIGIN + "/api/v1/",
        headers={"Origin": ORIGIN},
    )


def _run_cleanup(engine) -> None:
    with Session(engine) as db:
        tasks = [
            (job.id, job.attempt)
            for job in db.scalars(
                select(Job).where(
                    Job.kind == "document_cleanup", Job.status == "pending"
                )
            )
        ]
    for job_id, attempt in tasks:
        run_job(job_id, attempt)
    with Session(engine) as db:
        assert set(
            db.scalars(select(Job.status).where(Job.kind == "document_cleanup"))
        ) <= {"succeeded"}


@pytest.mark.anyio
async def test_document_http_contract_and_private_range(p1_documents):
    async with _client() as owner, _client() as other:
        await _account(owner, "DocumentOwner")
        await _account(other, "OtherOwner")
        base = (await owner.post("knowledge-bases", json={"name": "Documents"})).json()[
            "id"
        ]
        folder = (
            await owner.post(f"knowledge-bases/{base}/folders", json={"name": "Videos"})
        ).json()["id"]
        headers = {"Idempotency-Key": "one-upload"}
        data = {"knowledgeBaseId": base, "folderId": folder}
        source = b"\x00\x00\x00\x18ftypisom" + b"1234567890"
        files = {"file": ("clip.mp4", source, "video/mp4")}
        response, concurrent = await asyncio.gather(
            *[
                owner.post("documents", data=data, files=files, headers=headers)
                for _ in range(2)
            ]
        )
        assert response.status_code == 202, response.json()
        accepted = response.json()
        assert concurrent.status_code == 202 and concurrent.json() == accepted
        document, job = accepted["documentId"], accepted["jobId"]
        assert response.headers["location"] == f"/api/v1/documents/jobs/{job}"
        try:
            replay = await owner.post(
                "documents", data=data, files=files, headers=headers
            )
            assert replay.json() == accepted
            conflict = await owner.post(
                "documents",
                data=data,
                files={"file": ("clip.mp4", source + b"x", "video/mp4")},
                headers=headers,
            )
            assert conflict.status_code == 409
            assert conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"
            forged = await owner.post(
                "documents",
                data={**data, "ownerId": str(uuid4())},
                files=files,
                headers={"Idempotency-Key": "extra-field"},
            )
            assert forged.status_code == 422
            assert (
                await other.post("documents", data=data, files=files, headers=headers)
            ).status_code == 404
            assert (await other.get(f"documents/{document}/content")).status_code == 404
            assert (await other.get(f"documents/{document}/preview")).status_code == 404
            assert (
                await other.get(f"documents/{document}/download")
            ).status_code == 404
            assert (await other.delete(f"documents/{document}")).status_code == 404
            assert (await other.get(f"documents/jobs/{job}")).status_code == 404

            listing = await owner.get(
                f"documents/jobs?documentId={document}&status=pending"
            )
            assert [item["id"] for item in listing.json()["items"]] == [job]
            meta = (await owner.get(f"documents/{document}")).json()
            assert meta["folderId"] == folder
            assert meta["latestJobId"] == job
            assert meta["publishedVersionId"] is None

            redirect = await owner.get(f"documents/{document}/content")
            assert redirect.status_code == 303
            json_url = await owner.get(
                f"documents/{document}/content", headers={"Accept": "application/json"}
            )
            assert json_url.status_code == 200
            assert "no-store" in json_url.headers["Cache-Control"]
            preview = await owner.get(f"documents/{document}/preview")
            assert preview.status_code == 200
            assert "no-store" in preview.headers["Cache-Control"]
            url = preview.json()["url"]
            download = await owner.get(f"documents/{document}/download")
            assert download.status_code == 200
            assert "no-store" in download.headers["Cache-Control"]
            async with httpx.AsyncClient(trust_env=False) as objects:
                partial = await objects.get(
                    url, headers={"Range": "bytes=4-7", "Origin": ORIGIN}
                )
                assert partial.status_code == 206
                assert partial.content == b"ftyp"
                assert partial.headers["content-range"] == f"bytes 4-7/{len(source)}"
                assert partial.headers["access-control-allow-origin"] in {"*", ORIGIN}
                original = await objects.get(download.json()["url"])
                assert original.status_code == 200 and original.content == source
                assert original.headers["content-disposition"].startswith("attachment;")
                assert "clip.mp4" in original.headers["content-disposition"]
                unsigned = await objects.get(url.split("?", 1)[0])
                assert unsigned.status_code in (401, 403)
                await sleep(3)
                assert (await objects.get(url)).status_code == 403
        finally:
            assert (await owner.delete(f"documents/{document}")).status_code == 204
            assert (await owner.get(f"documents/{document}")).status_code == 404
            assert (await owner.get(f"documents/{document}/preview")).status_code == 404
            assert (
                await owner.get(f"documents/{document}/download")
            ).status_code == 404
            assert (
                await owner.delete(f"knowledge-bases/{base}/folders/{folder}")
            ).status_code == 204
            _run_cleanup(p1_documents)


@pytest.mark.anyio
async def test_office_preview_uses_only_the_published_version(p1_documents):
    async with _client() as owner, _client() as other:
        await _account(owner, "OfficeOwner")
        await _account(other, "OtherReader")
        response = await owner.post("knowledge-bases", json={"name": "Office previews"})
        assert response.status_code == 201
        base = UUID(response.json()["id"])
        document_id = uuid4()
        published_id, draft_id = uuid4(), uuid4()
        with Session(p1_documents) as db, db.begin():
            db.add(
                Document(
                    id=document_id,
                    knowledge_base_id=base,
                    name="report.docx",
                    original_filename="report.docx",
                    kind="word",
                    source="upload",
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    size_bytes=100,
                    processing_status="running",
                )
            )
            db.flush()
            db.add_all(
                DocumentVersion(id=id_, document_id=document_id)
                for id_ in (published_id, draft_id)
            )
            db.flush()
            for version_id, index, content in (
                (published_id, 1, "第二段"),
                (published_id, 0, "第一段"),
                (draft_id, 0, "未发布正文"),
            ):
                db.add(
                    DocumentChunk(
                        document_id=document_id,
                        document_version_id=version_id,
                        knowledge_base_id=base,
                        chunk_index=index,
                        content=content,
                        heading_path=[],
                        source_metadata={},
                    )
                )

        path = f"documents/{document_id}/preview"
        unavailable = await owner.get(path)
        assert unavailable.status_code == 409
        assert unavailable.json()["code"] == "INVALID_STATE"
        with Session(p1_documents) as db, db.begin():
            db.get(Document, document_id).published_version_id = published_id

        preview = await owner.get(path)
        assert preview.status_code == 200
        assert preview.json() == {"text": "第一段\n\n第二段", "truncated": False}
        assert (await other.get(path)).status_code == 404


@pytest.mark.anyio
async def test_citation_preview_locates_late_chunk_and_rejects_other_versions(p1_documents):
    async with _client() as owner, _client() as other:
        await _account(owner, "CitationOwner")
        await _account(other, "CitationOther")
        base = UUID((await owner.post("knowledge-bases", json={"name": "Cited office"})).json()["id"])
        document_id, live_version, draft_version = uuid4(), uuid4(), uuid4()
        cited_chunk, draft_chunk = uuid4(), uuid4()
        pieces = ["同样的内容"] * 110 + ["💡 前一段", "被引用的一段", "后续内容"]
        with Session(p1_documents) as db, db.begin():
            document = Document(
                id=document_id, knowledge_base_id=base,
                name="long.docx", original_filename="long.docx",
                kind="word", source="upload", media_type="application/msword",
                size_bytes=100, processing_status="ready",
            )
            db.add(document)
            db.flush()
            db.add_all([DocumentVersion(id=version, document_id=document_id)
                        for version in (live_version, draft_version)])
            db.flush()
            document.published_version_id = live_version
            for version, texts in ((live_version, pieces), (draft_version, ["未发布"])):
                for index, content in enumerate(texts):
                    chunk_id = draft_chunk if version == draft_version else cited_chunk if index == 111 else uuid4()
                    db.add(DocumentChunk(
                        id=chunk_id, document_id=document_id, document_version_id=version,
                        knowledge_base_id=base, chunk_index=index, content=content,
                        heading_path=["附录"], source_metadata={},
                    ))

        path = f"documents/{document_id}/preview"
        pair = {"documentVersionId": str(live_version), "chunkId": str(cited_chunk)}
        response = await owner.get(path, params=pair)
        assert response.status_code == 200
        assert "no-store" in response.headers["Cache-Control"]
        data = response.json()
        assert data["truncated"] is True
        location = data["citation"]
        assert location["headingPath"] == ["附录"]
        assert location["excerpt"] == "被引用的一段"
        encoded = data["text"].encode("utf-16-le")
        assert encoded[2 * location["startOffset"]:2 * location["endOffset"]].decode("utf-16-le") == location["excerpt"]
        assert (await owner.get(path, params={"chunkId": str(cited_chunk)})).status_code == 422
        assert (await other.get(path, params=pair)).status_code == 404
        for version, chunk in ((live_version, draft_chunk), (draft_version, draft_chunk)):
            assert (await owner.get(path, params={
                "documentVersionId": str(version), "chunkId": str(chunk)
            })).status_code == 404


@pytest.mark.anyio
async def test_plain_text_upload_indexes_and_previews_exact_original(p1_documents, monkeypatch):
    monkeypatch.setattr(ingestion, "embed", lambda texts: [[1, 0, 1] for _ in texts])
    original = "  \r\n  💡 Repetition marker abcdef\r\n"
    raw = original.encode("utf-8-sig")
    async with _client() as owner:
        await _account(owner, "PlainTextOwner")
        base = (await owner.post("knowledge-bases", json={"name": "Plain text exhibits"})).json()["id"]
        submitted = await owner.post(
            "documents",
            data={"knowledgeBaseId": base},
            files={"file": ("notes.txt", raw, "text/plain")},
            headers={"Idempotency-Key": "notes-txt"},
        )
        assert submitted.status_code == 202, submitted.json()
        document_id, job_id = (submitted.json()[key] for key in ("documentId", "jobId"))
        path = f"documents/{document_id}/preview"
        try:
            run_job(UUID(job_id), 1)
            detail = (await owner.get(f"documents/{document_id}")).json()
            assert (detail["kind"], detail["processingStatus"]) == ("text", "ready")
            version_id = UUID(detail["publishedVersionId"])
            chunk_ids = elasticsearch.search_chunks("Repetition", version_ids=[version_id], limit=5)
            assert len(chunk_ids) == 1
            preview = await owner.get(path, params={
                "documentVersionId": str(version_id), "chunkId": str(chunk_ids[0])
            })
            assert preview.status_code == 200, preview.json()
            result = preview.json()
            target = result["citation"]
            assert target["startLine"] == 2
            assert target["endLine"] == 2
            assert target["excerpt"] == original.strip()
            async with httpx.AsyncClient(trust_env=False) as storage:
                downloaded = await storage.get(result["url"])
            assert downloaded.status_code == 200
            assert downloaded.content == raw
            encoded = downloaded.content.decode("utf-8-sig").encode("utf-16-le")
            highlighted = encoded[target["startOffset"] * 2:target["endOffset"] * 2]
            assert highlighted.decode("utf-16-le") == target["excerpt"]
        finally:
            assert (await owner.delete(f"documents/{document_id}")).status_code == 204
            _run_cleanup(p1_documents)


@pytest.mark.anyio
async def test_retry_text_index_preserves_vector_work_and_old_version(
    p1_documents, monkeypatch
):
    embed_calls = []
    real_index = elasticsearch.index_chunks

    def controlled_embeddings(texts):
        embed_calls.extend(texts)
        return [[1, 0, 1] for _ in texts]

    def failing_index(version_id, chunks):
        raise elasticsearch.TextIndexUnavailable("deliberate temporary failure")

    monkeypatch.setattr(ingestion, "embed", controlled_embeddings)
    async with _client() as owner:
        await _account(owner, "DocumentOwner")
        base = (await owner.post("knowledge-bases", json={"name": "Corpus"})).json()[
            "id"
        ]
        submitted = await owner.post(
            "documents",
            data={"knowledgeBaseId": base},
            files={
                "file": (
                    "article.md",
                    b"# Heading\n\nRare sample word",
                    "text/markdown",
                )
            },
            headers={"Idempotency-Key": "original"},
        )
        assert submitted.status_code == 202, submitted.json()
        accepted = submitted.json()
        document_id, job_id = accepted["documentId"], accepted["jobId"]
        try:
            monkeypatch.setattr(elasticsearch, "index_chunks", failing_index)
            run_job(UUID(job_id), 1)
            failed = (await owner.get(f"documents/jobs/{job_id}")).json()
            old_draft = (await owner.get(f"documents/{document_id}")).json()[
                "publishedVersionId"
            ]
            assert old_draft is None
            assert (failed["status"], failed["stage"]) == ("failed", "text_index"), (
                failed
            )
            assert failed["failure"]["code"] == "TEXT_INDEX_UNAVAILABLE"
            assert len(embed_calls) == 1

            retry = await owner.post(
                f"documents/jobs/{job_id}/retry",
                headers={"Idempotency-Key": "retry-first"},
            )
            assert retry.status_code == 202, retry.json()
            assert (retry.json()["id"], retry.json()["attempt"]) == (job_id, 2)
            monkeypatch.setattr(elasticsearch, "index_chunks", real_index)
            run_job(UUID(job_id), 2)
            old = UUID(
                (await owner.get(f"documents/{document_id}")).json()[
                    "publishedVersionId"
                ]
            )
            old_chunks = elasticsearch.search_chunks("Rare", version_ids=[old], limit=5)
            assert len(old_chunks) == 1
            assert (
                elasticsearch.search_chunks("Heading", version_ids=[old], limit=5)
                == old_chunks
            )
            assert len(embed_calls) == 1
            with Session(p1_documents) as db:
                assert db.get(DocumentChunk, old_chunks[0]).heading_path == ["Heading"]

            rebuild = await owner.post(
                f"documents/{document_id}/reindex",
                headers={"Idempotency-Key": "rebuild"},
            )
            assert rebuild.status_code == 202, rebuild.json()
            rebuild_id = UUID(rebuild.json()["jobId"])
            duplicate = await owner.post(
                f"documents/{document_id}/reindex",
                headers={"Idempotency-Key": "duplicate"},
            )
            assert duplicate.json() == rebuild.json()
            during = (await owner.get(f"documents/{document_id}")).json()
            assert during["publishedVersionId"] == str(old)
            assert (
                elasticsearch.search_chunks("Rare", version_ids=[old], limit=5)
                == old_chunks
            )

            run_job(rebuild_id, 1)
            after = (await owner.get(f"documents/{document_id}")).json()
            assert after["processingStatus"] == "ready"
            current = UUID(after["publishedVersionId"])
            assert current != old
            current_chunks = elasticsearch.search_chunks(
                "Rare", version_ids=[current], limit=5
            )
            assert len(current_chunks) == 1 and current_chunks != old_chunks
            _run_cleanup(p1_documents)
            assert elasticsearch.search_chunks("Rare", version_ids=[old], limit=5) == []
            run_job(rebuild_id, 1)
            with Session(p1_documents) as db:
                assert (
                    db.get(Document, UUID(document_id)).published_version_id == current
                )
        finally:
            assert (await owner.delete(f"documents/{document_id}")).status_code == 204
            _run_cleanup(p1_documents)


@pytest.mark.anyio
async def test_deleted_document_stays_hidden_after_late_embedding(
    p1_documents, monkeypatch
):
    embedding_started = Event()
    finish_embedding = Event()

    def delayed_embedding(texts):
        embedding_started.set()
        if not finish_embedding.wait(timeout=10):
            raise TimeoutError("embedding trigger timed out")
        return [[1, 0, 1] for _ in texts]

    monkeypatch.setattr(ingestion, "embed", delayed_embedding)
    async with _client() as owner:
        await _account(owner, "DocumentOwner")
        base = (await owner.post("knowledge-bases", json={"name": "Corpus"})).json()[
            "id"
        ]
        submitted = await owner.post(
            "documents",
            data={"knowledgeBaseId": base},
            files={
                "file": ("deleted.md", b"# Heading\n\nDeleted source", "text/markdown")
            },
            headers={"Idempotency-Key": "deleted-source"},
        )
        assert submitted.status_code == 202, submitted.json()
        document_id, job_id = submitted.json()["documentId"], submitted.json()["jobId"]
        running = asyncio.create_task(asyncio.to_thread(run_job, UUID(job_id), 1))
        try:
            assert await asyncio.to_thread(embedding_started.wait, 7)
            assert (await owner.delete(f"documents/{document_id}")).status_code == 204
        finally:
            finish_embedding.set()
            await running
        assert (await owner.get(f"documents/{document_id}")).status_code == 404
        state = (await owner.get(f"documents/jobs/{job_id}")).json()
        assert state["status"] == "cancelled"
        with Session(p1_documents) as db:
            assert db.get(Document, UUID(document_id)) is None
            assert not list(
                db.scalars(
                    select(DocumentChunk).where(
                        DocumentChunk.document_id == UUID(document_id)
                    )
                )
            )
        _run_cleanup(p1_documents)


@pytest.mark.anyio
async def test_upload_rollback_records_cleanup_if_object_storage_is_unavailable(
    p1_documents, monkeypatch
):
    def fail_index_setup(*args):
        raise RuntimeError("index registration failed")

    def fail_removal(key):
        raise rustfs.StorageUnavailable("service temporarily unavailable")

    async with _client() as owner:
        await _account(owner, "DocumentOwner")
        base_id = (await owner.post("knowledge-bases", json={"name": "Corpus"})).json()[
            "id"
        ]
        owner_id = (await owner.get("auth/me")).json()["id"]
        with monkeypatch.context() as failures:
            failures.setattr(service, "_begin_index", fail_index_setup)
            failures.setattr(rustfs, "remove_object", fail_removal)
            with Session(p1_documents) as db:
                with pytest.raises(RuntimeError, match="index registration failed"):
                    service.upload(
                        db,
                        UUID(owner_id),
                        UUID(base_id),
                        None,
                        "failed-persistence",
                        BytesIO(b"# Heading\n\nSource"),
                        "source.md",
                    )
        with Session(p1_documents) as db:
            task = db.scalar(select(Job).where(Job.kind == "document_cleanup"))
            assert task.status == "pending"
            assert db.get(Document, UUID(task.payload["document_id"])) is None
            key = task.payload["object_key"]
        object_client, bucket = rustfs._get_target()
        assert object_client.head_object(Bucket=bucket, Key=key)["ContentLength"] > 0
        _run_cleanup(p1_documents)
        with pytest.raises(ClientError) as missing:
            object_client.head_object(Bucket=bucket, Key=key)
        assert missing.value.response["ResponseMetadata"]["HTTPStatusCode"] == 404
