from contextlib import nullcontext
import socket
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.v1.collection import router
from app.core.errors import register_error_handlers
from app.infrastructure.web_search import bocha
from app.modules.collection import web
from app.modules.jobs.service import JobError


@pytest.mark.parametrize("url", [
    "file:///etc/hosts",
    "http://127.0.0.1/",
    "http://[::ffff:127.0.0.1]/",
    "https://name:secret@example.com/",
    "https://example.com:6379/",
    "https://localhost/",
])
def test_unsafe_collection_targets_are_rejected(url):
    with pytest.raises(JobError) as error:
        web.normalize_url(url)
    assert error.value.failure["retryable"] is False


def test_normalization_preserves_query_and_removes_fragment():
    assert web.normalize_url("https://EXAMPLE.com:443/a?x=7&x=2#heading") == (
        "https://example.com/a?x=7&x=2"
    )


def test_fetch_pins_destination_and_revalidates_before_redirect(monkeypatch):
    requests = []

    def send(request):
        requests.append(request)
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/"})

    real_client = httpx.Client
    monkeypatch.setattr(web, "resolve_public_ip", lambda *args: "93.184.216.34")
    monkeypatch.setattr(
        web.httpx, "Client",
        lambda **options: real_client(transport=httpx.MockTransport(send), **options),
    )
    with pytest.raises(JobError):
        web.fetch_page("https://example.com/a", 5, lambda *_: nullcontext(SimpleNamespace()))
    assert len(requests) == 1
    assert requests[0].url.host == "93.184.216.34"
    assert requests[0].headers["Host"] == "example.com"
    assert requests[0].extensions["sni_hostname"] == "example.com"


def test_dns_resolution_rejects_mixed_public_and_nonpublic_addresses(monkeypatch):
    def resolve(host, port, **_):
        assert host == "example.com."
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("10.32.0.10", port)),
        ]

    monkeypatch.setattr(web.socket, "getaddrinfo", resolve)
    with pytest.raises(JobError) as error:
        web.resolve_public_ip("example.com", 443, 5)
    assert error.value.failure["code"] == "UNSAFE_WEB_URL"


def test_invalid_redirect_location_is_a_source_scoped_failure(monkeypatch):
    monkeypatch.setattr(web, "resolve_public_ip", lambda *args: "93.184.216.34")
    real_client = httpx.Client
    transport = httpx.MockTransport(lambda _: httpx.Response(302, headers={"Location": "https://[invalid"}))
    monkeypatch.setattr(web.httpx, "Client", lambda **options: real_client(transport=transport, **options))
    with pytest.raises(JobError) as error:
        web.fetch_page("https://example.com/a", 5, lambda *_: nullcontext(SimpleNamespace()))
    assert error.value.failure["code"] == "WEB_REDIRECT_INVALID"
    assert error.value.failure["retryable"] is False


def test_out_of_range_publication_timestamp_is_ignored():
    assert web.parse_published_at("0001-01-01T00:00:00+23:59") is None


def test_bocha_rejects_private_query_before_provider_call(monkeypatch):
    monkeypatch.setattr(bocha.httpx, "post", lambda *_, **__: pytest.fail("private input reached provider"))
    with pytest.raises(JobError) as error:
        bocha.web_search("PostgreSQL password：example-test-value")
    assert error.value.failure["code"] == "WEB_SEARCH_PRIVATE_QUERY"


@pytest.mark.parametrize("pages", ["unexpected", {"value": 42}, {"value": None}])
def test_bocha_reports_invalid_provider_shapes_as_search_failure(monkeypatch, pages):
    monkeypatch.setattr(bocha, "get_settings", lambda: SimpleNamespace(
        web_search_api_key=SecretStr("fixture"), web_search_base_url="https://search.example.com",
    ))
    monkeypatch.setattr(bocha.httpx, "post", lambda *_, **__: httpx.Response(
        200, request=httpx.Request("POST", "https://search.example.com"),
        json={"data": {"webPages": pages}},
    ))
    with pytest.raises(JobError) as error:
        bocha.web_search("PostgreSQL transaction isolation")
    assert error.value.failure["code"] == "WEB_SEARCH_UNAVAILABLE"
    assert error.value.failure["retryable"] is True


def test_web_extracts_article_metadata_and_omits_scripts_and_navigation():
    text = ("Transactional reads reuse an established snapshot. "
            "Choose the isolation mode according to the desired guarantee.")
    page = web._extract_page(f"""
        <html><head><title>Transaction guide</title>
        <meta property="og:site_name" content="Example Docs">
        <meta property="article:published_time" content="2026-12-07T13:00:00+08:00">
        </head><body><nav>home menu</nav><main><h1>Transactions</h1>
        <script>fake article</script><p>{text}</p></main><footer>site footer</footer></body></html>
    """.encode(), "text/html", None)
    assert page.title == "Transaction guide"
    assert page.source_name == "Example Docs"
    assert page.published_at.isoformat() == "2026-12-07T05:00:00+00:00"
    assert page.body_text == f"Transactions\n{text}"


def test_collection_router_contract_has_nine_authenticated_operations():
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(router, prefix="/api/v1")
    client = TestClient(app)
    paths = client.get("/openapi.json").json()["paths"]
    assert {
        operation["operationId"]
        for path in paths.values() for operation in path.values()
    } == {
        "listCollectionTasks", "createCollectionTask", "getCollectionTask",
        "retryCollectionTask", "listCollectionToolCalls", "listCollectionTaskMaterials",
        "listCollectedMaterials", "getCollectedMaterial", "setMaterialFavorite",
    }
    assert client.get("/api/v1/collection-tasks").status_code == 401
