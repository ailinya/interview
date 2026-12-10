import asyncio
import json
import os
from pathlib import Path
import tempfile
from uuid import UUID, uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app


ORIGIN = "http://127.0.0.1:5173"


def test_organization_openapi_operations():
    paths = app.openapi()["paths"]
    for path, method, operation in [
        ("/material-organizations", "post", "createOrganization"),
        ("/material-organizations/{taskId}", "get", "getOrganization"),
        ("/material-organizations/{taskId}/retry", "post", "retryOrganization"),
        ("/articles", "get", "listArticles"),
        ("/articles/batch-delete", "post", "deleteArticles"),
        ("/articles/{articleId}", "get", "getArticle"),
        ("/articles/{articleId}", "patch", "updateArticle"),
        ("/articles/{articleId}", "delete", "deleteArticle"),
        ("/articles/{articleId}/versions", "get", "listArticleVersions"),
        ("/articles/{articleId}/versions/{articleVersionId}", "get", "getArticleVersion"),
        ("/articles/{articleId}/imports", "post", "importArticleVersion"),
    ]:
        assert paths[f"/api/v1{path}"][method]["operationId"] == operation


@pytest.fixture
def organization_database(monkeypatch):
    test_url = os.environ.get("P2_TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set P2_TEST_DATABASE_URL to run PostgreSQL tests")
    schema = f"p2_org_{uuid4().hex}"
    admin = create_engine(test_url)
    url = make_url(test_url).update_query_dict(
        {"options": f"-csearch_path={schema},public"}
    )
    engine = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"))
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    monkeypatch.setenv("APP_ORIGIN", ORIGIN)
    monkeypatch.setenv("SESSION_SECRET", "local-p2-organization-tests-signing-key")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "3")
    get_settings.cache_clear()
    try:
        from app.modules.organization import imports, service

        monkeypatch.setattr(service, "dispatch_job", lambda _: False)
        monkeypatch.setattr(imports, "dispatch_job", lambda _: False)
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.attributes["version_table_schema"] = schema
        command.upgrade(config, "head")
        yield engine
    finally:
        get_settings.cache_clear()
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def client():
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=f"{ORIGIN}/api/v1/",
        headers={"Origin": ORIGIN},
    )


async def account(http, name):
    payload = {"username": name, "password": "organization-test-password"}
    registration = await http.post("auth/register", json=payload)
    assert registration.status_code == 201
    response = await http.post("auth/login", json=payload)
    assert response.status_code == 200
    http.headers["Authorization"] = f"Bearer {response.json()['accessToken']}"
    return response.json()["user"]["id"]


def material(engine, owner, title):
    from app.modules.collection.models import CollectedMaterial

    material_id = uuid4()
    with Session(engine) as db, db.begin():
        db.add(CollectedMaterial(
            id=material_id, owner_id=UUID(owner), url_key=material_id.hex,
            source_url=f"https://example.com/{material_id}", title=title,
            body_text=f"{title} 原始正文", summary="概要", tags=["事务"],
        ))
    return str(material_id)


async def start_organization(http, material_ids, title, key):
    return await http.post(
        "material-organizations",
        json={
            "materialIds": material_ids, "title": title, "instructions": "保留出处",
            "focus": "隔离级别", "outline": ["场景", "总结"],
        },
        headers={"Idempotency-Key": key},
    )


def provider_article(source_numbers):
    return {
        "title": "事务隔离概览",
        "summary": "事务隔离概述",
        "sections": [{"heading": "隔离级别", "source_numbers": source_numbers}],
        "key_points": ["可重复读"], "knowledge_points": ["并发更新"],
        "category": "数据库", "tags": ["事务"],
        "markdown": "# 事务隔离\n\n可重复读 [1] 是一种事务隔离级别。",
    }


@pytest.mark.parametrize("markdown", [
    "并发更新参见 [999]。",
    "并发更新参见 [1, 999]。",
    "并发更新参见 [^999]。",
    "参见 [原资料][notes]。\n\n[notes]: <https://invented.example.com/>",
    "原始段落。\n\n[1]: https://invented.example.com/",
    "参见 [999](https://invented.example.com/)。",
    "参见 ![图片](https://invented.example.com/image.png)。",
])
def test_organization_rejects_invented_markdown_citations(monkeypatch, markdown):
    from app.modules.jobs.service import JobError
    from app.modules.organization import generation

    result = {**provider_article([1]), "markdown": markdown}
    monkeypatch.setattr(generation.qwen, "structured_response", lambda *_, **__: result)
    sources = [{"number": 1, "title": "真实来源", "body": "事务概要", "url": "https://example.com"}]

    with pytest.raises(JobError) as error:
        generation.generate_article({"title": "事务"}, sources)
    assert error.value.failure["code"] == "MODEL_RESPONSE_INVALID"


def test_organization_accepts_numeric_code_examples_and_appends_original_source(monkeypatch):
    from app.modules.organization import generation

    markdown = (
        "# 示例\n\n源文 [1] 使用 `values[999]` 和 `https://example.com/api`。\n\n"
        "```python\nprint(values[999], 'https://example.com/api')\n```\n\n"
        "参见[已选素材](https://example.com)。"
    )
    result = {**provider_article([1]), "markdown": markdown}
    monkeypatch.setattr(generation.qwen, "structured_response", lambda *_, **__: result)
    sources = [{"number": 1, "title": "真实来源", "body": "代码", "url": "https://example.com"}]

    article = generation.generate_article({"title": "示例"}, sources)
    assert article.markdown == markdown
    assert generation.append_sources(article.markdown, sources).endswith(
        "\n\n## 引用来源\n\n- [1] [真实来源](<https://example.com>)\n"
    )


@pytest.mark.parametrize(("defect", "feedback"), [
    ("provider_json", "JSON"),
    ("schema", "JSON"),
    ("section", "source_numbers"),
    ("markdown_citation", "编号"),
    ("reference_definition", "链接"),
    ("open_fence", "代码块"),
])
def test_organization_regenerates_invalid_draft_with_validation_feedback(monkeypatch, defect, feedback):
    from app.modules.jobs.service import JobError
    from app.modules.organization import generation

    responses = {
        "schema": {**provider_article([1]), "tags": []},
        "section": provider_article([999]),
        "markdown_citation": {**provider_article([1]), "markdown": "旧网页脚注 [^999]。"},
        "reference_definition": {
            **provider_article([1]), "markdown": "参见 [其他网站][docs]。\n\n[docs]: https://invented.example/",
        },
        "open_fence": {**provider_article([1]), "markdown": "示例\n\n```python\nx = 1"},
    }
    calls = []

    def respond(schema, messages, **_):
        assert schema is generation.GeneratedArticle
        calls.append(json.loads(messages[1][1]))
        if len(calls) == 1:
            if defect == "provider_json":
                raise JobError("MODEL_RESPONSE_INVALID", "模型响应格式不符合预期")
            return responses[defect]
        return provider_article([1])

    monkeypatch.setattr(generation.qwen, "structured_response", respond)
    configuration = {"title": "事务"}
    sources = [{"number": 1, "title": "真实来源", "body": "代码", "url": "https://example.com"}]

    article = generation.generate_article(configuration, sources)

    assert article.markdown == provider_article([1])["markdown"]
    assert len(calls) == 2
    assert calls[0] == {"configuration": configuration, "materials": sources}
    assert calls[1]["configuration"] == configuration
    assert calls[1]["materials"] == sources
    assert feedback in calls[1]["validationFeedback"]


@pytest.mark.parametrize(("raw", "cleaned"), [
    ("在 AGENTS.md 和 SOUL.md 中配置智能体。", "在 AGENTS.md 和 SOUL.md 中配置智能体。"),
    ("参见 [**项目文档**](https://invented.example.com/)。", "参见 **项目文档**。"),
    ('参见 [项目文档](<https://example.com/unrelated> "标题")。', "参见 项目文档。"),
    ("参见 [配置文件](config.toml)。", "参见 配置文件。"),
    ("参见 [接口](https://example.com/function(test))。", "参见 接口。"),
    ("参见 [原资料](https&#58;//invented.example.com/)。", "参见 原资料。"),
    ("参见 [1](https://invented.example.com/)。", "参见 [1]。"),
    ("项目文档 <https://invented.example.com/> 见 [1]。", "项目文档  见 [1]。"),
    ("项目文档 https://invented.example.com/。", "项目文档 。"),
    ("项目文档 www.invented.unknowntld。", "项目文档 。"),
])
def test_organization_removes_unselected_links_without_regenerating(monkeypatch, raw, cleaned):
    from app.modules.organization import generation

    preserved = (
        "\n\n参见[已选素材](https://example.com) 和 `[项目文档](https://invented.example.com/)`。"
        "\n\n```markdown\n[项目文档](https://invented.example.com/)\n```"
    )
    calls = []

    def respond(*_, **__):
        calls.append(1)
        return {**provider_article([1]), "markdown": raw + preserved}

    monkeypatch.setattr(generation.qwen, "structured_response", respond)
    sources = [{"number": 1, "title": "真实来源", "body": "正文", "url": "https://example.com"}]

    article = generation.generate_article({"title": "示例"}, sources)

    assert article.markdown == cleaned + preserved
    assert len(calls) == 1


@pytest.mark.parametrize("digest_first", [False, True])
def test_organization_keeps_page_footnotes_out_of_material_citations(monkeypatch, digest_first):
    from app.modules.organization import generation

    original_body = "智能体能够执行任务。[2][1]\n已有多种实现。[3]示例使用 `values[7]`。"
    cleaned_body = "智能体能够执行任务。\n已有多种实现。示例使用 `values[7]`。"
    sources = [{"number": 1, "title": "智能体", "body": original_body, "url": "https://example.com/agent"}]
    if digest_first:
        monkeypatch.setattr(generation, "DIRECT_INPUT_LIMIT", 0)

    def respond(schema, messages, **_):
        prompt, payload = messages[0][1], json.loads(messages[1][1])
        if schema is generation.MaterialDigest:
            assert payload["material"]["body"] == cleaned_body
            return {"evidence": cleaned_body}
        assert payload["materials"][0]["body"] == cleaned_body
        assert "本次可用的素材编号：[1]" in prompt
        assert "原网页的脚注" in prompt
        return provider_article([1])

    monkeypatch.setattr(generation.qwen, "structured_response", respond)

    article = generation.generate_article({"title": "智能体"}, sources)

    assert article.sections[0].source_numbers == [1]
    assert sources[0]["body"] == original_body
    assert "- [1] [智能体](<https://example.com/agent>)" in generation.append_sources(article.markdown, sources)


def test_organization_distills_large_materials_without_losing_sources(monkeypatch):
    from app.modules.organization import generation

    calls = []

    def respond(schema, messages, *, method=None):
        assert method == "json_mode"
        assert "JSON" in messages[0][1]
        assert json.dumps(schema.model_json_schema(), ensure_ascii=False) in messages[0][1]
        payload = json.loads(messages[1][1])
        calls.append(payload)
        if schema is generation.MaterialDigest:
            return {"evidence": f"要点 {payload['material']['number']}"}
        return provider_article([1, 2])

    monkeypatch.setattr(generation.qwen, "structured_response", respond)
    configuration = {"title": "整理标题"}
    sources = [
        {"number": 1, "title": "来源 [一]", "body": "甲" * 50_000, "url": "https://example.com/甲"},
        {"number": 2, "title": "来源二", "body": "乙" * 50_000, "url": "https://example.com/乙"},
    ]
    article = generation.generate_article(configuration, sources)
    assert [call["material"] for call in calls[:2]] == sources
    assert [material["body"] for material in calls[2]["materials"]] == ["要点 1", "要点 2"]
    assert article.sections[0].source_numbers == [1, 2]
    assert r"[来源 \[一\]](<https://example.com/%E7%94%B2>)" in generation.append_sources(article.markdown, sources)


def test_structured_model_timeout_is_reported_as_retryable(monkeypatch):
    import httpx
    from openai import APITimeoutError

    from app.ai.models import qwen
    from app.modules.jobs.service import JobError
    from app.modules.organization.generation import MaterialDigest

    class TimingOutModel:
        def with_structured_output(self, *args, **kwargs):
            return self

        def invoke(self, messages):
            raise APITimeoutError(request=httpx.Request("POST", "https://example.com"))

    monkeypatch.setattr(qwen, "chat_model", lambda **_: TimingOutModel())
    with pytest.raises(JobError) as error:
        qwen.structured_response(MaterialDigest, [("human", "fixture")])
    assert error.value.failure["code"] == "MODEL_TIMEOUT"
    assert error.value.failure["retryable"] is True


def test_organization_recovers_from_direct_timeout_using_source_digests(monkeypatch):
    from app.modules.jobs.service import JobError
    from app.modules.organization import generation

    sources = [
        {"number": 1, "title": "来源一", "body": "甲" * 45_000, "url": "https://example.com/one"},
        {"number": 2, "title": "来源二", "body": "乙" * 17_000, "url": "https://example.com/two"},
    ]
    calls = []

    def respond(schema, messages, **_):
        payload = json.loads(messages[1][1])
        calls.append(payload)
        if len(calls) == 1:
            assert payload["materials"] == sources
            raise JobError("MODEL_TIMEOUT", "模型请求超时")
        if schema is generation.MaterialDigest:
            return {"evidence": f"要点 {payload['material']['number']}"}
        return provider_article([1, 2])

    monkeypatch.setattr(generation.qwen, "structured_response", respond)

    article = generation.generate_article({"title": "整理标题"}, sources)
    assert [call["material"] for call in calls[1:3]] == sources
    assert calls[3]["materials"] == [
        {**sources[0], "body": "要点 1"}, {**sources[1], "body": "要点 2"},
    ]
    assert article.sections[0].source_numbers == [1, 2]


def run_job(job_id, attempt=1):
    from app.modules.jobs.service import run_job as run_worker_job

    run_worker_job(UUID(job_id), attempt)


@pytest.mark.anyio
async def test_organization_generates_title_when_omitted(organization_database, monkeypatch):
    from app.modules.organization import generation

    provider_calls = []

    def respond(schema, messages, *, method):
        provider_calls.append((schema, method))
        return {**provider_article([1]), "title": "事务隔离入门"}

    monkeypatch.setattr(generation.qwen, "structured_response", respond)
    async with client() as owner:
        user_id = await account(owner, "OrganizationAutoTitleOwner")
        source = material(organization_database, user_id, "事务隔离")
        accepted = await owner.post(
            "material-organizations", json={"materialIds": [source]},
            headers={"Idempotency-Key": "auto-title"},
        )
        assert accepted.status_code == 202, accepted.text

        task_id = accepted.json()["id"]
        run_job(task_id)
        task = (await owner.get(f"material-organizations/{task_id}")).json()
        assert task["status"] == "succeeded", task
        assert provider_calls == [(generation.GeneratedArticle, "json_mode")]
        article_url = f"articles/{task['articleId']}"
        article = (await owner.get(article_url)).json()
        assert article["title"] == "事务隔离入门"
        assert "## 引用来源" in article["markdown"]
        version = (await owner.get(f"{article_url}/versions/{article['currentVersionId']}")).json()
        assert version["title"] == article["title"]


@pytest.mark.anyio
async def test_organization_excludes_only_the_previous_successful_task(organization_database, monkeypatch):
    from app.modules.organization import generation

    provider_materials = []

    def respond(_schema, messages, **_):
        materials = json.loads(messages[1][1])["materials"]
        provider_materials.append([(item["number"], item["title"]) for item in materials])
        return provider_article([item["number"] for item in materials])

    monkeypatch.setattr(generation.qwen, "structured_response", respond)
    async with client() as owner:
        owner_id = await account(owner, "OrganizationPreviousSourcesOwner")
        earlier = material(organization_database, owner_id, "较早素材")
        previous = material(organization_database, owner_id, "上次素材")
        fresh = material(organization_database, owner_id, "新素材")
        history = []
        for material_id, key in [(earlier, "earlier"), (previous, "previous")]:
            response = await start_organization(owner, [material_id], "旧笔记", key)
            assert response.status_code == 202, response.text
            task_id = response.json()["id"]
            run_job(task_id)
            task = (await owner.get(f"material-organizations/{task_id}")).json()
            assert task["status"] == "succeeded"
            history.append(task["articleId"])

        duplicate = await start_organization(owner, [previous], "重复整理", "duplicate")
        assert duplicate.status_code == 409, duplicate.text
        assert duplicate.json()["code"] == "ORGANIZATION_NO_NEW_MATERIALS"

        response = await start_organization(owner, [fresh, previous, earlier], "新笔记", "mixed")
        assert response.status_code == 202, response.text
        task_id = response.json()["id"]
        run_job(task_id)
        task = (await owner.get(f"material-organizations/{task_id}")).json()
        assert task["status"] == "succeeded", task
        assert provider_materials == [[(1, "较早素材")], [(1, "上次素材")], [(1, "新素材"), (2, "较早素材")]]
        article = (await owner.get(f"articles/{task['articleId']}")).json()
        assert [source["materialId"] for source in article["sources"]] == [fresh, earlier]
        previous_article = (await owner.get(f"articles/{history[-1]}")).json()
        assert [source["materialId"] for source in previous_article["sources"]] == [previous]


@pytest.mark.anyio
async def test_organization_admission_is_account_scoped_and_replays_at_limit(
    organization_database,
):
    async with client() as owner, client() as other:
        owner_id = await account(owner, "OrganizationQuotaOwner")
        other_id = await account(other, "OrganizationQuotaOther")
        source = material(organization_database, owner_id, "整理素材")
        other_source = material(organization_database, other_id, "另一个来源")
        first = await start_organization(owner, [source], "整理笔记", "submission-0")
        assert first.status_code == 202
        for index in range(1, 14):
            accepted = await start_organization(owner, [source], "整理笔记", f"submission-{index}")
            assert accepted.status_code == 202
        responses = await asyncio.gather(*[
            start_organization(owner, [source], "整理笔记", key)
            for key in ("concurrent-1", "concurrent-2")
        ])
        assert sorted(response.status_code for response in responses) == [202, 429]
        limited = next(response for response in responses if response.status_code == 429)
        assert limited.json()["code"] == "RATE_LIMITED"
        replay = await start_organization(owner, [source], "整理笔记", "submission-0")
        assert replay.status_code == 202 and replay.json() == first.json()
        assert (await start_organization(other, [other_source], "另一份笔记", "submission-0")).status_code == 202


@pytest.mark.anyio
async def test_organization_retry_snapshot_and_concurrent_article_updates(
    organization_database, monkeypatch
):
    from app.modules.collection.models import CollectedMaterial
    from app.modules.organization import generation
    from app.modules.organization.models import ArticleVersion

    provider_inputs = []

    def respond(schema, messages, *, method=None):
        assert schema is generation.GeneratedArticle
        payload = json.loads(messages[1][1])
        provider_inputs.append(payload)
        if len(provider_inputs) <= 2:
            return provider_article([999])
        return provider_article([1, 2])

    monkeypatch.setattr(generation.qwen, "structured_response", respond)
    async with client() as owner, client() as other, client() as guest:
        user_id = await account(owner, "OrganizationOwner")
        other_id = await account(other, "OrganizationOther")
        material_a = material(organization_database, user_id, "来源一")
        material_b = material(organization_database, user_id, "来源二")
        material_other = material(organization_database, other_id, "他人素材")

        assert (await guest.get("articles")).status_code == 401
        response = await start_organization(owner, [material_a, material_other], "越权", "cross")
        assert response.status_code == 404
        assert response.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
        assert (await start_organization(owner, [material_a, material_a], "重复", "duplicate")).status_code == 422

        accepted = await start_organization(owner, [material_b, material_a], "事务笔记", "create")
        assert accepted.status_code == 202, accepted.text
        assert accepted.json()["status"] == "pending"
        task_id = accepted.json()["id"]
        task_url = f"material-organizations/{task_id}"
        assert accepted.headers["location"] == f"/api/v1/{task_url}"
        assert (await start_organization(owner, [material_b, material_a], "事务笔记", "create")).json() == accepted.json()
        assert (await start_organization(owner, [material_b, material_a], "不同标题", "create")).status_code == 409
        assert (await other.get(task_url)).status_code == 404

        run_job(task_id)
        failed = (await owner.get(task_url)).json()
        assert failed["status"] == "failed" and failed["articleId"] is None
        assert failed["failure"]["code"] == "MODEL_RESPONSE_INVALID"
        with Session(organization_database) as db, db.begin():
            db.get(CollectedMaterial, UUID(material_a)).body_text = "更新的上游素材正文"
            db.get(CollectedMaterial, UUID(material_a)).title = "更新的上游标题"
            db.delete(db.get(CollectedMaterial, UUID(material_b)))

        retry_url = f"{task_url}/retry"
        assert (await other.post(retry_url, headers={"Idempotency-Key": "retry"})).status_code == 404
        retried = await owner.post(retry_url, headers={"Idempotency-Key": "retry"})
        assert retried.status_code == 202 and retried.json()["status"] == "pending"
        assert (await owner.post(retry_url, headers={"Idempotency-Key": "retry"})).json() == retried.json()
        run_job(task_id, 1)
        assert len(provider_inputs) == 2
        run_job(task_id, 2)
        run_job(task_id, 2)
        assert len(provider_inputs) == 3
        assert "source_numbers" in provider_inputs[1]["validationFeedback"]
        assert provider_inputs[0] == provider_inputs[2]
        assert provider_inputs[2]["configuration"] == {
            "title": "事务笔记", "instructions": "保留出处", "focus": "隔离级别",
            "outline": ["场景", "总结"],
        }
        assert [item["body"] for item in provider_inputs[2]["materials"]] == ["来源二 原始正文", "来源一 原始正文"]
        task = (await owner.get(task_url)).json()
        assert task["status"] == "succeeded"
        assert (await owner.post(retry_url, headers={"Idempotency-Key": "retry-again"})).status_code == 409

        article_id = task["articleId"]
        article_url = f"articles/{article_id}"
        article = await owner.get(article_url)
        assert article.status_code == 200
        saved = article.json()
        assert saved["title"] == "事务笔记"
        version_id = saved["currentVersionId"]
        assert (await other.get(article_url)).status_code == 404
        assert [source["materialId"] for source in saved["sources"]] == [material_b, material_a]
        assert saved["sources"][1]["title"] == "来源一"
        assert saved["sources"][0]["url"] in saved["markdown"]
        with Session(organization_database) as db:
            version = db.get(ArticleVersion, UUID(version_id))
            assert version.title == "事务笔记"
            assert version.outline_data["sections"] == [{"heading": "隔离级别", "source_numbers": [1, 2]}]
            assert version.outline_data["knowledge_points"] == ["并发更新"]

        etag = {"If-Match": article.headers["etag"]}
        missing = await owner.patch(article_url, json={"title": "无版本条件"})
        assert missing.status_code == 428 and missing.json()["code"] == "ARTICLE_VERSION_REQUIRED"
        for invalid in ({}, {"title": None}, {"markdown": None}, {"ownerId": other_id}):
            assert (await owner.patch(article_url, json=invalid, headers=etag)).status_code == 422

        same = await owner.patch(article_url, json={"title": "事务笔记"}, headers=etag)
        assert same.json() == saved and same.headers["etag"] == etag["If-Match"]
        updates = await asyncio.gather(*(
            owner.patch(article_url, json={"title": title, "markdown": "编辑后的正文"}, headers=etag)
            for title in ["修改 甲", "修改 乙"]
        ))
        assert sorted(item.status_code for item in updates) == [200, 412]
        current, conflict = sorted(updates, key=lambda response: response.status_code)
        assert conflict.json()["code"] == "ARTICLE_VERSION_CONFLICT"
        assert current.headers["etag"] != etag["If-Match"]
        assert current.json()["sources"] == saved["sources"]
        assert current.json() == (await owner.get(article_url)).json()
        assert (await owner.get(f"{article_url}/versions/{version_id}")).json()["markdown"] == saved["markdown"]
        first_page = (await owner.get(f"{article_url}/versions", params={"limit": 1})).json()
        assert [item["version"] for item in first_page["items"]] == [2]
        rest = (await owner.get(f"{article_url}/versions", params={"cursor": first_page["nextCursor"]})).json()
        assert [item["version"] for item in rest["items"]] == [1]
        assert (await other.get(f"{article_url}/versions/{version_id}")).status_code == 404
        assert (await owner.get("articles", params={"q": "修改"})).json()["items"][0]["id"] == article_id
        assert (await owner.get("articles", params={"q": "事务笔记"})).json()["items"] == []


@pytest.mark.anyio
async def test_import_reuse_atomic_deletion_and_document_provenance(
    organization_database, monkeypatch, tmp_path
):
    from app.infrastructure.storage import rustfs
    from app.modules.documents import ingestion
    from app.modules.documents import service as document_service
    from app.modules.documents.models import Document, DocumentChunk
    from app.modules.organization import generation
    from app.modules.organization.models import ArticleImport

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(document_service, "dispatch_job", lambda _: False)
    monkeypatch.setattr(ingestion, "dispatch_job", lambda _: False)
    monkeypatch.setattr(ingestion, "embed", lambda texts: [[1.0, 0.0, 0.0] for _ in texts])
    monkeypatch.setattr(ingestion.elasticsearch, "index_chunks", lambda *_: None)
    monkeypatch.setattr(generation.qwen, "structured_response", lambda *_, **__: provider_article([1]))
    written_objects = {}
    fail_next_write = False

    def save(key, stream, size, _):
        nonlocal fail_next_write
        data = stream.read()
        assert len(data) == size
        written_objects[key] = data
        if fail_next_write:
            fail_next_write = False
            raise rustfs.StorageUnavailable("write confirmation failed")

    monkeypatch.setattr(rustfs, "store_object", save)
    monkeypatch.setattr(rustfs, "remove_object", lambda key: written_objects.pop(key, None))
    monkeypatch.setattr(rustfs, "download_object", lambda key, path: path.write_bytes(written_objects[key]))
    monkeypatch.setattr(rustfs, "sign_get", lambda key, *_: f"https://objects.example.com/{key}")

    async def generate(http, source_id, title, key):
        response = await start_organization(http, [source_id], title, key)
        assert response.status_code == 202, response.text
        task_id = response.json()["id"]
        run_job(task_id)
        task = (await http.get(f"material-organizations/{task_id}")).json()
        assert task["status"] == "succeeded"
        return task["articleId"]

    async def delete_many(http, payload, key):
        return await http.post("articles/batch-delete", json=payload, headers={"Idempotency-Key": key})

    async with client() as owner, client() as other:
        owner_id = await account(owner, "ImportOwner")
        other_id = await account(other, "ImportOther")
        material_id = material(organization_database, owner_id, "导入来源")
        other_material = material(organization_database, other_id, "另一个来源")
        article_id = await generate(owner, material_id, "笔记甲", "note-a")
        second_id = await generate(owner, material(organization_database, owner_id, "来源乙"), "笔记乙", "note-b")
        third_id = await generate(owner, material(organization_database, owner_id, "来源丙"), "笔记丙", "note-c")
        fourth_id = await generate(owner, material(organization_database, owner_id, "来源丁"), "笔记丁", "note-d")
        other_article = await generate(other, other_material, "他人的文章", "note-other")
        article_url = f"articles/{article_id}"
        source = await owner.get(article_url)
        old_version = source.json()["currentVersionId"]
        old_markdown = source.json()["markdown"]
        edited = await owner.patch(
            article_url, json={"markdown": "新版本正文"}, headers={"If-Match": source.headers["etag"]}
        )
        assert edited.status_code == 200
        new_version = edited.json()["currentVersionId"]

        base = (await owner.post("knowledge-bases", json={"name": "导入测试"})).json()["id"]
        other_base = (await other.post("knowledge-bases", json={"name": "不可访问"})).json()["id"]
        folder = (await owner.post(f"knowledge-bases/{base}/folders", json={"name": "目标"})).json()["id"]
        import_url = f"{article_url}/imports"
        payload = {"articleVersionId": old_version, "knowledgeBaseId": base, "folderId": None}

        async def submit(key, data=payload, http=owner):
            return await http.post(import_url, json=data, headers={"Idempotency-Key": key})

        assert (await submit("not-owner", http=other)).json()["code"] == "RESOURCE_NOT_FOUND"
        assert (await submit("not-target-owner", {**payload, "knowledgeBaseId": other_base})).json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
        assert (await submit("no-version", {**payload, "articleVersionId": str(uuid4())})).json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
        assert (await submit("no-folder-null", {key: value for key, value in payload.items() if key != "folderId"})).status_code == 422

        fail_next_write = True
        assert (await submit("storage-retry")).status_code == 503
        assert not written_objects
        with Session(organization_database) as db:
            assert db.scalar(select(func.count()).select_from(ArticleImport)) == 0
            assert db.scalar(select(func.count()).select_from(Document)) == 0

        concurrent = await asyncio.gather(submit("storage-retry"), submit("duplicate"))
        assert sorted(item.status_code for item in concurrent) == [200, 202]
        reused, created = sorted(concurrent, key=lambda response: response.status_code)
        assert reused.json() == created.json()
        document_id = created.json()["documentId"]
        document_job = created.json()["jobId"]
        assert created.headers["location"] == reused.headers["location"] == f"/api/v1/documents/jobs/{document_job}"
        original = next(iter(written_objects.values()))
        assert original == old_markdown.encode("utf-8")
        assert (await submit("storage-retry", {**payload, "folderId": folder})).status_code == 409
        assert (await submit("second-destination", {**payload, "folderId": folder})).status_code == 202
        newest = await submit("new-version", {**payload, "articleVersionId": new_version})
        assert newest.status_code == 202
        assert newest.json()["documentId"] != document_id
        assert len(written_objects) == 3

        response = await delete_many(owner, {"scope": "selected", "articleIds": [article_id, other_article]}, "mixed")
        assert response.status_code == 404
        assert (await owner.get(article_url)).status_code == 200
        response = await delete_many(owner, {"scope": "selected", "articleIds": [second_id]}, "selected")
        assert response.json() == {"deletedCount": 1}
        assert (await owner.get(f"articles/{second_id}")).status_code == 404
        assert (await owner.delete(f"articles/{third_id}")).status_code == 204
        assert (await owner.get(f"articles/{third_id}")).status_code == 404
        favorite = (await owner.get("articles", params={"q": "笔记甲"})).json()["items"]
        assert [row["id"] for row in favorite] == [article_id]
        all_articles = await delete_many(owner, {"scope": "all"}, "all")
        assert all_articles.json() == {"deletedCount": 2}
        assert (await delete_many(owner, {"scope": "all"}, "all")).json() == {"deletedCount": 2}
        assert (await owner.get(f"articles/{fourth_id}")).status_code == 404
        assert (await owner.get(article_url)).status_code == 404
        assert (await owner.get(f"{article_url}/versions/{old_version}")).status_code == 404
        assert (await other.get(f"articles/{other_article}")).status_code == 200

        run_job(document_job)
        assert (await owner.get(f"documents/jobs/{document_job}")).json()["status"] == "succeeded"
        metadata = (await owner.get(f"documents/{document_id}")).json()
        assert metadata["source"] == "article_import" and metadata["processingStatus"] == "ready"
        assert (await other.get(f"documents/{document_id}")).status_code == 404

        def assert_provenance(version_id):
            with Session(organization_database) as db:
                chunks = list(db.scalars(select(DocumentChunk).where(
                    DocumentChunk.document_version_id == UUID(version_id)
                ).order_by(DocumentChunk.chunk_index)))
                assert any("可重复读" in chunk.content for chunk in chunks)
                assert any("example.com" in chunk.content for chunk in chunks)
                for chunk in chunks:
                    assert chunk.source_metadata["articleVersionId"] == old_version
                    assert chunk.source_metadata["articleSources"] == source.json()["sources"]
                return str(chunks[0].id)

        published = metadata["publishedVersionId"]
        chunk_id = assert_provenance(published)
        preview = await owner.get(f"documents/{document_id}/preview", params={
            "documentVersionId": published, "chunkId": chunk_id,
        })
        assert preview.status_code == 200
        assert "可重复读" in preview.json()["citation"]["excerpt"]
        download = await owner.get(f"documents/{document_id}/download")
        assert download.status_code == 200
        key = download.json()["url"].removeprefix("https://objects.example.com/")
        assert written_objects[key] == original

        reindex = await owner.post(f"documents/{document_id}/reindex", headers={"Idempotency-Key": "reindex"})
        assert reindex.status_code == 202
        run_job(reindex.json()["jobId"])
        reindexed = (await owner.get(f"documents/{document_id}")).json()["publishedVersionId"]
        assert reindexed != published
        assert_provenance(reindexed)
