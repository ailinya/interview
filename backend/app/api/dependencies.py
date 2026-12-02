from typing import Annotated

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import Problem
from app.core.session_tokens import SessionCredential, inspect_session_token
from app.infrastructure.database.session import get_database
from app.modules.auth.models import User
from app.modules.auth.service import find_session_user


Database = Annotated[Session, Depends(get_database)]
ExpectedUserId = Annotated[str | None, Header(alias="X-Expected-User-Id")]
_BEARER = HTTPBearer(scheme_name="BearerAuth", bearerFormat="JWT", auto_error=False)


def optional_session(
    authorization: Annotated[HTTPAuthorizationCredentials | None, Depends(_BEARER)],
) -> SessionCredential | None:
    if authorization is None:
        return None
    return inspect_session_token(authorization.credentials)


OptionalSession = Annotated[SessionCredential | None, Depends(optional_session)]


def require_session(credential: OptionalSession) -> SessionCredential:
    if credential is None:
        raise Problem(401, "AUTH_REQUIRED", "会话无效或缺失")
    return credential


def require_expected_user(user: User | None, expected_user_id: str | None) -> None:
    if (
        user is not None
        and expected_user_id is not None
        and str(user.id) != expected_user_id
    ):
        raise Problem(401, "AUTH_REQUIRED", "会话无效或缺失")


def current_user(
    credential: Annotated[SessionCredential, Depends(require_session)],
    db: Database,
    expected_user_id: ExpectedUserId = None,
) -> User:
    user = find_session_user(db, credential)
    if user is None:
        raise Problem(401, "AUTH_REQUIRED", "会话无效或缺失")
    require_expected_user(user, expected_user_id)
    return user


CurrentUser = Annotated[User, Depends(current_user)]
