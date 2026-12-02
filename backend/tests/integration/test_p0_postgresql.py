import asyncio
import os
from datetime import datetime, timedelta, timezone
from hashlib import pbkdf2_hmac, sha256
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import httpx
import jwt
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.main import app


ORIGIN = "https://zhiyu.test"
PASSWORD = "test-password-42"
SIGNING_KEY = "local-integration-test-key-for-zhiyu-sessions-tests"
JWT_ISSUER = "zhiyu"
JWT_AUDIENCE = "zhiyu-web"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
def postgres():
    test_url = os.getenv("P0_TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set P0_TEST_DATABASE_URL to run PostgreSQL integration tests")
    url = make_url(test_url)
    schema = f"p0_test_{uuid4().hex}"
    bootstrap_engine = create_engine(url)
    with bootstrap_engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"))
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_url = url.update_query_dict({"options": f"-csearch_path={schema},public"})
    scoped_engine = create_engine(scoped_url)
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv(
            "DATABASE_URL", scoped_url.render_as_string(hide_password=False)
        )
        environment.setenv("APP_ORIGIN", ORIGIN)
        environment.setenv("SESSION_SECRET", SIGNING_KEY)
        get_settings.cache_clear()
        try:
            config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
            config.attributes["version_table_schema"] = schema
            command.upgrade(config, "head")
            yield scoped_engine
        finally:
            get_settings.cache_clear()
            scoped_engine.dispose()
            with bootstrap_engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            bootstrap_engine.dispose()


def browser():
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=ORIGIN + "/api/v1/",
        headers={"Origin": ORIGIN},
    )


async def register(client, username):
    return await client.post(
        "auth/register", json={"username": username, "password": PASSWORD}
    )


async def login(client, username, password=PASSWORD):
    response = await client.post(
        "auth/login", json={"username": username, "password": password}
    )
    if response.status_code == 200:
        payload = response.json()
        assert payload["tokenType"] == "Bearer"
        client.headers["Authorization"] = f"Bearer {payload['accessToken']}"
    return response


@pytest.mark.anyio
async def test_registration_and_session_lifecycle(postgres):
    async with browser() as user:
        registered = await register(user, "SessionTester")
        assert registered.status_code == 201
        assert set(registered.json()) == {"id", "username", "displayName", "avatarUrl"}
        assert (await user.get("auth/me")).status_code == 401
        invalid = await login(user, "sessiontester", "wrong-password")
        assert invalid.json()["code"] == "INVALID_CREDENTIALS"
        response = await login(user, "sessiontester")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "set-cookie" not in response.headers
        assert set(response.json()) == {"accessToken", "tokenType", "user"}
        assert response.json()["user"] == registered.json()
        token = response.json()["accessToken"]
        with postgres.connect() as connection:
            password_hash = connection.scalar(
                text("SELECT password_hash FROM users WHERE username = 'SessionTester'")
            )
            stored_session = connection.execute(
                text(
                    "SELECT token_hash, expires_at FROM user_sessions WHERE user_id = :id"
                ),
                {"id": registered.json()["id"]},
            ).one()
        assert password_hash.startswith("$argon2id$")
        assert stored_session.token_hash == sha256(token.encode()).hexdigest()
        claims = jwt.decode(
            token,
            SIGNING_KEY,
            algorithms=["HS256"],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["exp", "iat", "sub", "jti", "iss", "aud"]},
        )
        assert claims["sub"] == registered.json()["id"]
        assert claims["exp"] == int(stored_session.expires_at.timestamp())
        assert (await user.get("auth/me")).json() == registered.json()
        with postgres.begin() as connection:
            connection.execute(
                text(
                    "UPDATE user_sessions SET expires_at = created_at + interval '1 microsecond'"
                    " WHERE user_id = (SELECT id FROM users WHERE username = 'SessionTester')"
                )
            )
        assert (await user.get("auth/me")).status_code == 401
        expired = await user.post(
            "auth/logout", headers={"X-Expected-User-Id": str(uuid4())}
        )
        assert expired.status_code == 204
        assert "set-cookie" not in expired.headers
        renewed = await login(user, "sessiontester")
        old_token = renewed.json()["accessToken"]
        assert old_token != token
        logout = await user.post("auth/logout")
        assert logout.status_code == 204
        assert "set-cookie" not in logout.headers
        user.headers.pop("Origin")
        assert (
            await user.post("auth/logout", headers={"Referer": ORIGIN + "/account"})
        ).status_code == 204
        revoked = await user.get(
            "auth/me", headers={"Authorization": f"Bearer {old_token}"}
        )
        assert revoked.status_code == 401


@pytest.mark.anyio
async def test_migrates_legacy_password_after_success_and_rejects_old_opaque_token(
    postgres,
):
    user_id = uuid4()
    salt = b"unit-test-salt12"
    digest = pbkdf2_hmac("sha256", PASSWORD.encode(), salt, 600_000).hex()
    legacy_password_hash = "$".join(("pbkdf2_sha256", "600000", salt.hex(), digest))
    legacy_token = token_urlsafe(32)
    with postgres.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (id, username, password_hash, display_name)"
                " VALUES (:id, 'LegacyTester', :password, 'Legacy')"
            ),
            {"id": user_id, "password": legacy_password_hash},
        )
        connection.execute(
            text(
                "INSERT INTO user_sessions (token_hash, user_id, expires_at)"
                " VALUES (:digest, :id, now() + interval '1 hour')"
            ),
            {"digest": sha256(legacy_token.encode()).hexdigest(), "id": user_id},
        )
    async with browser() as client:
        opaque = await client.get(
            "auth/me", headers={"Authorization": f"Bearer {legacy_token}"}
        )
        assert opaque.status_code == 401
        assert opaque.json()["code"] == "AUTH_REQUIRED"
        assert opaque.headers["www-authenticate"] == "Bearer"
        assert (
            await login(client, "LegacyTester", "wrong-password")
        ).status_code == 401
        with postgres.connect() as connection:
            query = text("SELECT password_hash FROM users WHERE id = :id")
            assert connection.scalar(query, {"id": user_id}) == legacy_password_hash
        assert (await login(client, "LegacyTester")).status_code == 200
        with postgres.connect() as connection:
            assert connection.scalar(query, {"id": user_id}).startswith("$argon2id$")
        assert (await client.get("auth/me")).json()["id"] == str(user_id)


@pytest.mark.anyio
async def test_jwt_verification_checks_signature_required_claims_and_database_identity(
    postgres,
):
    async with browser() as client:
        account = (await register(client, "JWTTester")).json()
        now = datetime.now(timezone.utc)
        claims = {
            "sub": account["id"],
            "jti": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(hours=1),
            "iss": JWT_ISSUER,
            "aud": JWT_AUDIENCE,
        }
        invalid_claims = [
            {**claims, "sub": str(uuid4())},
            {**claims, "iat": now + timedelta(hours=1)},
            {**claims, "exp": now - timedelta(seconds=1)},
            {**claims, "iss": "different-test-issuer"},
            {**claims, "aud": ["zhiyu-web", "another-test-client"]},
            {**claims, "jti": "invalid-session-id"},
            {**claims, "iat": str(int(now.timestamp()))},
            *[
                {key: value for key, value in claims.items() if key != required}
                for required in claims
            ],
        ]
        rejected = [
            jwt.encode(
                claims, "different-integration-signature-key-value", algorithm="HS256"
            ),
            jwt.encode(claims, SIGNING_KEY, algorithm="HS384"),
            *[
                jwt.encode(payload, SIGNING_KEY, algorithm="HS256")
                for payload in invalid_claims
            ],
        ]
        accepted = jwt.encode(claims, SIGNING_KEY, algorithm="HS256")
        with postgres.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO user_sessions (token_hash, user_id, expires_at)"
                    " VALUES (:digest, :id, now() + interval '2 hours')"
                ),
                [
                    {"digest": sha256(token.encode()).hexdigest(), "id": account["id"]}
                    for token in [accepted, *rejected]
                ],
            )
        assert (
            await client.get("auth/me", headers={"Authorization": f"Bearer {accepted}"})
        ).json() == account
        cookie_only = await client.get(
            "auth/me", headers={"Cookie": f"zhiyu_session={accepted}"}
        )
        assert cookie_only.status_code == 401
        assert cookie_only.json()["code"] == "AUTH_REQUIRED"
        assert cookie_only.headers["www-authenticate"] == "Bearer"
        cookie_logout = await client.post(
            "auth/logout", headers={"Cookie": f"zhiyu_session={accepted}"}
        )
        assert cookie_logout.status_code == 204
        assert "set-cookie" not in cookie_logout.headers
        assert (
            await client.get("auth/me", headers={"Authorization": f"Bearer {accepted}"})
        ).json() == account
        for token in rejected:
            response = await client.get(
                "auth/me", headers={"Authorization": f"Bearer {token}"}
            )
            assert response.status_code == 401
            assert response.json()["code"] == "AUTH_REQUIRED"
            assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.anyio
async def test_bearer_login_rotates_only_after_valid_credentials_without_browser_headers(
    postgres,
):
    async with browser() as client:
        client.headers.pop("Origin")
        assert (await register(client, "RotationTester")).status_code == 201
        initial = await login(client, "RotationTester")
        assert initial.status_code == 200
        first_token = initial.json()["accessToken"]
        assert (await login(client, "RotationTester", "wrong")).status_code == 401
        assert (await client.get("auth/me")).status_code == 200
        rotated = await login(client, "RotationTester")
        assert rotated.status_code == 200
        assert rotated.json()["accessToken"] != first_token
        old_session = await client.get(
            "auth/me", headers={"Authorization": f"Bearer {first_token}"}
        )
        assert old_session.status_code == 401
        assert (await client.get("auth/me")).status_code == 200
        assert (await client.post("auth/logout")).status_code == 204
        assert (await client.get("auth/me")).status_code == 401
        client.headers.pop("Authorization")
        assert (await client.post("auth/logout")).status_code == 204


@pytest.mark.anyio
async def test_case_insensitive_registration_is_unique_under_concurrency(postgres):
    async with browser() as one, browser() as two:
        responses = await asyncio.gather(
            register(one, "Concurrent"), register(two, "concurrent")
        )
    assert sorted(response.status_code for response in responses) == [201, 409]
    conflict = next(response for response in responses if response.status_code == 409)
    assert conflict.json()["code"] == "USERNAME_TAKEN"


@pytest.mark.anyio
async def test_stale_tab_cannot_read_write_or_log_out_the_new_session(postgres):
    async with browser() as client:
        for username in ("FirstTabAccount", "SecondTabAccount"):
            assert (await register(client, username)).status_code == 201
        first = (await login(client, "FirstTabAccount")).json()["user"]
        second = (await login(client, "SecondTabAccount")).json()["user"]
        existing = await client.post(
            "knowledge-bases", json={"name": "第二个账号的资料"}
        )
        assert existing.status_code == 201

        stale_headers = {"X-Expected-User-Id": first["id"]}
        for response in [
            await client.get("auth/me", headers=stale_headers),
            await client.get("knowledge-bases", headers=stale_headers),
            await client.post(
                "knowledge-bases", json={"name": "旧页面的写入"}, headers=stale_headers
            ),
            await client.post("auth/logout", headers=stale_headers),
        ]:
            assert response.status_code == 401
            assert response.json()["code"] == "AUTH_REQUIRED"
            assert "set-cookie" not in response.headers

        invalid_expectation = await client.post(
            "auth/logout", headers={"X-Expected-User-Id": "invalid"}
        )
        assert invalid_expectation.status_code == 401
        assert "set-cookie" not in invalid_expectation.headers
        assert (await client.get("auth/me")).json() == second
        active_headers = {"X-Expected-User-Id": second["id"]}
        current = await client.get("knowledge-bases", headers=active_headers)
        assert current.json()["items"] == [existing.json()]
        assert (
            await client.post("auth/logout", headers=active_headers)
        ).status_code == 204
        assert (
            await client.post("auth/logout", headers=stale_headers)
        ).status_code == 204


@pytest.mark.anyio
async def test_knowledge_and_folder_ownership_and_mutations(postgres):
    async with browser() as owner, browser() as other:
        for client, username in [(owner, "OwnerTester"), (other, "OtherTester")]:
            assert (await register(client, username)).status_code == 201
            assert (await login(client, username)).status_code == 200
        created = await owner.post(
            "knowledge-bases", json={"name": "资料", "description": "旧描述"}
        )
        assert created.status_code == 201
        assert (
            created.headers["location"]
            == "/api/v1/knowledge-bases/" + created.json()["id"]
        )
        path = "knowledge-bases/" + created.json()["id"]
        forged = await owner.patch(path, json={"ownerId": str(uuid4())})
        assert forged.status_code == 422
        assert (await owner.patch(path, json={})).status_code == 422
        assert (await owner.patch(path, json={"description": "新描述"})).json()[
            "description"
        ] == "新描述"
        detail = await owner.get(path)
        assert detail.json()["name"] == "资料"
        assert detail.headers["cache-control"] == "no-store"
        assert (await other.get("knowledge-bases")).json() == {
            "items": [],
            "nextCursor": None,
        }
        assert (await other.get(path)).json()["code"] == "RESOURCE_NOT_FOUND"
        assert (await other.patch(path, json={"name": "未授权"})).status_code == 404
        assert (await other.delete(path)).status_code == 404
        parent = await owner.post(path + "/folders", json={"name": "父级"})
        assert parent.status_code == 201
        parent_id = parent.json()["id"]
        parent_path = f"{path}/folders/{parent_id}"
        duplicates = await asyncio.gather(
            *(owner.post(path + "/folders", json={"name": "重复"}) for _ in range(2))
        )
        assert sorted(response.status_code for response in duplicates) == [201, 409]
        child = await owner.post(
            path + "/folders", json={"name": "子级", "parentFolderId": parent_id}
        )
        assert child.status_code == 201
        child_path = path + "/folders/" + child.json()["id"]
        assert (
            await owner.get(path + "/folders", params={"folderId": parent_id})
        ).json()["items"] == [child.json()]
        assert (await owner.patch(child_path, json={"name": "改名"})).json()[
            "name"
        ] == "改名"
        assert (await owner.get(child_path)).json()["name"] == "改名"
        assert (await other.get(child_path)).status_code == 404
        assert (await other.get(path + "/documents")).status_code == 404
        other_base = await other.post("knowledge-bases", json={"name": "自己的库"})
        other_path = "knowledge-bases/" + other_base.json()["id"]
        unrelated = await other.get(
            other_path + "/folders", params={"folderId": parent_id}
        )
        assert unrelated.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
        unrelated_create = await other.post(
            other_path + "/folders",
            json={"name": "未授权", "parentFolderId": parent_id},
        )
        assert unrelated_create.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
        assert (await owner.delete(parent_path)).json()["code"] == "CONTAINER_NOT_EMPTY"
        assert (await owner.delete(path)).json()["code"] == "CONTAINER_NOT_EMPTY"
        assert (await owner.delete(child_path)).status_code == 204
        assert (await owner.delete(parent_path)).status_code == 204
        assert (await other.delete(other_path)).status_code == 204


@pytest.mark.anyio
async def test_document_search_paginates_the_current_folder(postgres):
    async with browser() as user:
        assert (await register(user, "SearchTester")).status_code == 201
        assert (await login(user, "SearchTester")).status_code == 200
        knowledge_base = (
            await user.post("knowledge-bases", json={"name": "文档"})
        ).json()
        kb_id = knowledge_base["id"]
        path = "knowledge-bases/" + kb_id
        folder = (await user.post(path + "/folders", json={"name": "归档"})).json()[
            "id"
        ]
        with postgres.begin() as connection:
            insert = text(
                "INSERT INTO documents (id, knowledge_base_id, folder_id, name, original_filename,"
                " kind, media_type, size_bytes, source) VALUES (:id, :kb, :folder, :name, :name,"
                " 'pdf', 'application/pdf', 125, 'upload')"
            )
            for name, location in [
                ("指南03.pdf", None),
                ("指南01.pdf", None),
                ("其他.pdf", None),
                ("指南02.pdf", folder),
            ]:
                connection.execute(
                    insert,
                    {"id": uuid4(), "kb": kb_id, "folder": location, "name": name},
                )
        query = {"q": "指南", "limit": 1}
        first = (await user.get(path + "/documents", params=query)).json()
        assert first["items"][0]["name"] == "指南01.pdf"
        assert first["items"][0]["sizeBytes"] == 125
        next_page = await user.get(
            path + "/documents", params={**query, "cursor": first["nextCursor"]}
        )
        assert [item["name"] for item in next_page.json()["items"]] == ["指南03.pdf"]
        assert next_page.json()["nextCursor"] is None
        same_cursor_new_folder = await user.get(
            path + "/documents",
            params={**query, "folderId": folder, "cursor": first["nextCursor"]},
        )
        assert same_cursor_new_folder.status_code == 422
        assert (await user.delete(path + "/folders/" + folder)).json()[
            "code"
        ] == "CONTAINER_NOT_EMPTY"


@pytest.mark.anyio
async def test_concurrent_folder_create_and_delete_preserve_parent_relation(postgres):
    async with browser() as client:
        assert (await register(client, "FolderRaceTester")).status_code == 201
        assert (await login(client, "FolderRaceTester")).status_code == 200
        base = (await client.post("knowledge-bases", json={"name": "目录竞争"})).json()
        path = f"knowledge-bases/{base['id']}"
        parent = (await client.post(path + "/folders", json={"name": "父级"})).json()
        parent_path = f"{path}/folders/{parent['id']}"
        created, deleted = await asyncio.gather(
            client.post(
                path + "/folders",
                json={"name": "同时创建", "parentFolderId": parent["id"]},
            ),
            client.delete(parent_path),
        )
        assert (created.status_code, deleted.status_code) in {(201, 409), (404, 204)}
        if created.status_code == 201:
            assert (await client.get(parent_path)).status_code == 200
            child_path = f"{path}/folders/{created.json()['id']}"
            assert (await client.get(child_path)).json()["parentFolderId"] == parent[
                "id"
            ]
        else:
            assert (await client.get(parent_path)).status_code == 404
            assert created.json()["code"] == "RELATED_RESOURCE_NOT_FOUND"
