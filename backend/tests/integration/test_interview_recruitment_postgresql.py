from io import BytesIO
from uuid import UUID
from zipfile import ZipFile

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from test_p0_postgresql import anyio_backend, browser, login, postgres, register  # noqa: F401


POSITION = {"name": "后端工程师", "requirements": "熟悉 PostgreSQL", "responsibilities": "设计数据模型", "headcount": 2}


async def create_position(client, key, **options):
    return await client.post("positions", json={**POSITION, **options}, headers={"Idempotency-Key": key})


async def _account(client, username):
    assert (await register(client, username)).status_code == 201
    response = await login(client, username)
    assert response.status_code == 200
    return UUID(response.json()["user"]["id"])


def docx_bytes():
    archive = BytesIO()
    with ZipFile(archive, "w") as docx:
        docx.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>')
    return archive.getvalue()


@pytest.mark.anyio
async def test_positions_status_filter_scope_and_idempotency(postgres):
    async with browser() as owner, browser() as other:
        await _account(owner, "position-owner")
        await _account(other, "position-other")
        assert (await create_position(owner, "bad", headcount=0)).status_code == 422
        created = await create_position(owner, "create")
        assert created.status_code == 201, created.text
        position = created.json()
        assert position["status"] == "not_started"
        assert (await create_position(owner, "create")).json() == position
        assert (await create_position(owner, "create", headcount=3)).status_code == 409
        path = f"positions/{position['id']}"
        assert (await other.patch(path, json={"status": "started"})).status_code == 404
        assert (await owner.patch(path, json={"status": "started"})).json()["status"] == "started"
        assert (await owner.get("positions", params={"status": "started"})).json()["items"][0]["id"] == position["id"]
        assert (await owner.get("positions", params={"status": "ended"})).json()["items"] == []
        assert (await other.get("positions")).json()["items"] == []
        newer = (await create_position(owner, "newer", status="ended")).json()
        page = (await owner.get("positions", params={"limit": 1})).json()
        assert page["items"][0]["id"] == newer["id"]
        cursor = page["nextCursor"]
        assert (await owner.get("positions", params={"cursor": cursor})).json()["items"][0]["id"] == position["id"]
        assert (await other.get("positions", params={"cursor": cursor})).status_code == 422


@pytest.mark.anyio
async def test_resume_upload_parse_failure_retry_and_owner_scope(postgres, monkeypatch):
    from app.modules.documents.parsers.chunks import Section
    from app.modules.jobs.service import JobError, run_job
    from app.modules.question_generation import service as generation
    from app.modules.recruitment import service
    from app.workers import resumes

    objects = {}
    dispatched = []
    parse_calls = []
    generation_dispatches = []

    def parse(path):
        parse_calls.append(path.suffix)
        assert path.read_bytes()
        if len(parse_calls) == 1:
            raise JobError("PARSER_UNAVAILABLE", "解析服务暂不可用")
        if path.suffix == ".pdf":
            return [Section(text="\0\n ")]
        return [
            Section(text="工作经历", source_metadata={"blockType": "paragraph_title"}),
            Section(text="服务端开发"),
            Section(text="数据库优化\n应用监控", source_metadata={"blockType": "list"}),
        ]

    monkeypatch.setattr(service.rustfs, "store_object", lambda key, stream, size, mime: objects.update({key: stream.read()}))
    monkeypatch.setattr(resumes.rustfs, "download_object", lambda key, path: path.write_bytes(objects[key]))
    monkeypatch.setattr(resumes, "parse_document", parse)
    monkeypatch.setattr(service, "dispatch_job", dispatched.append)
    monkeypatch.setattr(generation, "dispatch_job", generation_dispatches.append)

    async with browser() as owner, browser() as other:
        owner_id = await _account(owner, "resume-owner")
        other_id = await _account(other, "resume-other")
        position_id = (await create_position(owner, "position", status="ended")).json()["id"]
        alternate_position = (await create_position(owner, "alternate-position")).json()["id"]
        foreign_position = (await create_position(other, "foreign-position")).json()["id"]
        source = (await owner.post("knowledge-bases", json={"name": "岗位面试资料"})).json()["id"]
        foreign_source = (await other.post("knowledge-bases", json={"name": "其他面试资料"})).json()["id"]

        async def upload(client, key, filename="resume.docx", content=None, email="candidate@example.org"):
            return await client.post(
                "candidates", headers={"Idempotency-Key": key},
                data={"name": "候选人", "email": email, "positionId": position_id},
                files={"file": (filename, content if content is not None else docx_bytes())},
            )

        assert (await upload(other, "foreign")).status_code == 404
        assert (await upload(owner, "bad-email", email="incomplete")).status_code == 422
        assert (await upload(owner, "bad-type", "resume.txt", b"plain text")).status_code == 415
        assert (await upload(owner, "bad-pdf", "resume.pdf", b"invalid contents")).status_code == 415
        created = await upload(owner, "first")
        assert created.status_code == 202, created.text
        candidate = created.json()
        assert candidate["parseStatus"] == "queued" and "resumeText" not in candidate
        assert (await upload(owner, "first")).json() == candidate
        assert (await upload(owner, "first", email="other@example.org")).status_code == 409
        assert len(objects) == 1 and len(dispatched) == 1
        candidate_id = candidate["id"]
        path = f"candidates/{candidate_id}"
        assert (await other.get(path)).status_code == 404
        assert (await other.get("candidates", params={"positionId": position_id})).status_code == 404
        assert (await other.post(f"{path}/retry", headers={"Idempotency-Key": "foreign"})).status_code == 404

        async def request_generation(client, key, position, base):
            return await client.post("questions/generations", headers={"Idempotency-Key": key}, json={
                "positionId": position,
                "candidateId": candidate_id,
                "source": {"type": "knowledge_base", "knowledgeBaseId": base},
                "count": 1,
                "difficulty": "medium",
            })

        unparsed = await request_generation(owner, "not-ready", position_id, source)
        assert unparsed.status_code == 409 and unparsed.json()["code"] == "RESUME_NOT_READY"
        mismatched = await request_generation(owner, "mismatch", alternate_position, source)
        assert mismatched.status_code == 409 and mismatched.json()["code"] == "CANDIDATE_POSITION_MISMATCH"
        forbidden = await request_generation(other, "forbidden", foreign_position, foreign_source)
        assert forbidden.status_code == 404
        assert generation_dispatches == []

        job_id = dispatched[-1]
        run_job(job_id, 1)
        failed = (await owner.get(path)).json()
        assert failed["parseStatus"] == "failed" and failed["failure"]["retryable"]
        assert failed["resumeText"] is None and failed["resumeBlocks"] is None
        retry = await owner.post(f"{path}/retry", headers={"Idempotency-Key": "retry"})
        assert retry.status_code == 202 and retry.json()["parseStatus"] == "queued"
        run_job(job_id, 2)
        complete = (await owner.get(path)).json()
        assert complete["parseStatus"] == "succeeded" and complete["failure"] is None
        assert complete["resumeText"] == "工作经历\n\n服务端开发\n\n数据库优化\n应用监控"
        assert complete["resumeBlocks"] == [
            {"kind": "heading", "text": "工作经历"},
            {"kind": "paragraph", "text": "服务端开发"},
            {"kind": "list_item", "text": "数据库优化"},
            {"kind": "list_item", "text": "应用监控"},
        ]
        assert parse_calls == [".docx", ".docx"]
        accepted = await request_generation(owner, "ready", position_id, source)
        assert accepted.status_code == 202, accepted.text
        assert generation_dispatches == [UUID(accepted.json()["id"])]
        assert (await owner.post(f"{path}/retry", headers={"Idempotency-Key": "retry"})).json() == retry.json()
        assert (await owner.post(f"{path}/retry", headers={"Idempotency-Key": "after-success"})).status_code == 409

        empty_pdf = await upload(owner, "empty-resume", "resume.pdf", b"%PDF-1.4\n")
        assert empty_pdf.status_code == 202
        run_job(dispatched[-1], 1)
        empty_path = f"candidates/{empty_pdf.json()['id']}"
        no_content = (await owner.get(empty_path)).json()
        assert no_content["failure"]["code"] == "NO_PARSED_CONTENT"
        assert not no_content["failure"]["retryable"]
        assert (await owner.post(f"{empty_path}/retry", headers={"Idempotency-Key": "no-content"})).status_code == 409

        for params, expected in (({"parseStatus": "succeeded", "positionId": position_id}, [candidate_id]),
                                 ({"parseStatus": "queued"}, []), ({"positionId": alternate_position}, [])):
            items = (await owner.get("candidates", params=params)).json()["items"]
            assert [item["id"] for item in items] == expected
            assert all("resumeText" not in item and "resumeBlocks" not in item for item in items)

        with pytest.raises(IntegrityError), postgres.begin() as db:
            db.execute(text("UPDATE interview_candidates SET owner_id=:owner WHERE id=:candidate"),
                       {"owner": other_id, "candidate": candidate_id})

        with Session(postgres) as db:
            context = service.get_generation_context(db, owner_id, UUID(position_id), UUID(candidate_id))
            assert context.position_name == POSITION["name"]
            assert context.resume_text == complete["resumeText"]
