import httpx
import pytest

from app.main import app


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        yield client


@pytest.mark.parametrize(
    ("method", "path", "operation"),
    [
        ("POST", "/auth/register", "registerUser"),
        ("POST", "/auth/login", "loginUser"),
        ("GET", "/auth/me", "getCurrentUser"),
        ("POST", "/auth/logout", "logoutUser"),
        ("GET", "/knowledge-bases", "listKnowledgeBases"),
        ("POST", "/knowledge-bases", "createKnowledgeBase"),
        ("GET", "/knowledge-bases/{knowledgeBaseId}", "getKnowledgeBase"),
        ("PATCH", "/knowledge-bases/{knowledgeBaseId}", "updateKnowledgeBase"),
        ("DELETE", "/knowledge-bases/{knowledgeBaseId}", "deleteKnowledgeBase"),
        ("GET", "/knowledge-bases/{knowledgeBaseId}/folders", "listFolders"),
        ("POST", "/knowledge-bases/{knowledgeBaseId}/folders", "createFolder"),
        ("GET", "/knowledge-bases/{knowledgeBaseId}/folders/{folderId}", "getFolder"),
        (
            "PATCH",
            "/knowledge-bases/{knowledgeBaseId}/folders/{folderId}",
            "renameFolder",
        ),
        (
            "DELETE",
            "/knowledge-bases/{knowledgeBaseId}/folders/{folderId}",
            "deleteFolder",
        ),
        ("GET", "/knowledge-bases/{knowledgeBaseId}/documents", "listDocuments"),
    ],
)
def test_p0_operation_is_exposed(method, path, operation):
    schema = app.openapi()
    assert schema["paths"]["/api/v1" + path][method.lower()]["operationId"] == operation


def test_openapi_exposes_bearer_scheme_and_optional_rotation_and_logout():
    schema = app.openapi()
    schemes = schema["components"]["securitySchemes"]
    assert schemes == {
        "BearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
    }
    required = {"BearerAuth": []}
    paths = schema["paths"]
    assert paths["/api/v1/auth/me"]["get"]["security"] == [required]
    for operation in ("login", "logout"):
        security = paths[f"/api/v1/auth/{operation}"]["post"]["security"]
        assert required in security and {} in security


@pytest.mark.parametrize(
    "headers",
    [
        {
            "Origin": "https://elsewhere.invalid",
            "Referer": "http://testserver/register",
        },
        {"Origin": "null", "Referer": "http://testserver/register"},
        {"Referer": "https://elsewhere.invalid/account"},
    ],
)
@pytest.mark.anyio
async def test_state_change_rejects_mismatched_or_opaque_browser_origin(
    client, headers
):
    response = await client.post("/api/v1/auth/logout", headers=headers)
    assert response.status_code == 403
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "UNTRUSTED_ORIGIN"


@pytest.mark.anyio
async def test_validation_formats_field_error_without_echoing_input(client):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "tester",
            "password": ["sensitive-value"],
            "ownerId": "other",
        },
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_FAILED"
    assert ("body", "password") in {
        (error["location"], error["field"]) for error in response.json()["errors"]
    }
    assert "sensitive-value" not in response.text


@pytest.mark.anyio
async def test_protected_endpoint_rejects_missing_session_before_connecting(client):
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"
    assert response.headers["www-authenticate"] == "Bearer"
    assert "no-store" in response.headers["cache-control"]
