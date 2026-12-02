from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from re import fullmatch
from uuid import UUID, uuid4

import jwt

from app.core.config import get_settings
from app.core.errors import Problem


_ISSUER = "zhiyu"
_AUDIENCE = "zhiyu-web"
_ALGORITHM = "HS256"
_REQUIRED_CLAIMS = ["sub", "jti", "iat", "exp", "iss", "aud"]


@dataclass(frozen=True)
class SessionCredential:
    digest: str
    subject: UUID


def _signing_key() -> bytes | None:
    secret = get_settings().session_secret
    if secret is None:
        return None
    value = secret.get_secret_value().strip()
    key = value.encode("utf-8")
    if len(key) < 32 or value == "replace-with-local-session-secret":
        return None
    return key


def digest_session_token(token: str) -> str:
    return sha256(token.encode("ascii")).hexdigest()


def new_session_token(user_id: UUID, issued_at: datetime, expires_at: datetime) -> str:
    key = _signing_key()
    if key is None:
        raise Problem(503, "SERVICE_UNAVAILABLE", "服务暂时不可用")
    return jwt.encode(
        {
            "sub": str(user_id),
            "jti": str(uuid4()),
            "iat": issued_at,
            "exp": expires_at,
            "iss": _ISSUER,
            "aud": _AUDIENCE,
        },
        key,
        algorithm=_ALGORITHM,
    )


def inspect_session_token(token: str | None) -> SessionCredential | None:
    if token is None or len(token) > 4096:
        return None
    if not fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token):
        return None
    key = _signing_key()
    if key is None:
        return None
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=[_ALGORITHM],
            issuer=_ISSUER,
            audience=_AUDIENCE,
            options={"require": _REQUIRED_CLAIMS, "strict_aud": True},
        )
        subject = UUID(claims["sub"])
        session_id = UUID(claims["jti"])
        if (
            str(subject) != claims["sub"]
            or str(session_id) != claims["jti"]
            or type(claims["iat"]) is not int
            or type(claims["exp"]) is not int
        ):
            return None
    except (jwt.InvalidTokenError, ValueError, OverflowError, TypeError):
        return None
    return SessionCredential(digest_session_token(token), subject)
