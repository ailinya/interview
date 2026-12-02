from datetime import datetime, timedelta, timezone
from re import fullmatch

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Problem
from app.core.passwords import hash_password, verify_password
from app.core.session_tokens import (
    SessionCredential,
    digest_session_token,
    new_session_token,
)
from app.modules.auth.models import User, UserSession
from app.modules.auth.schemas import Login, Registration


def register(db: Session, credentials: Registration) -> User:
    user = User(
        username=credentials.username,
        display_name=credentials.display_name or credentials.username,
        password_hash=hash_password(credentials.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if (
            getattr(getattr(error.orig, "diag", None), "constraint_name", None)
            != "uq_users_username_lower"
        ):
            raise
        raise Problem(409, "USERNAME_TAKEN", "用户名已被使用") from None
    return user


def find_session_user(db: Session, credential: SessionCredential) -> User | None:
    statement = (
        select(User)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            UserSession.token_hash == credential.digest,
            UserSession.user_id == credential.subject,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > func.now(),
        )
    )
    return db.scalar(statement)


def login(
    db: Session, credentials: Login, previous_session: SessionCredential | None
) -> tuple[User, str]:
    user = None
    if fullmatch(r"[A-Za-z0-9_.-]+", credentials.username):
        user = db.scalar(
            select(User).where(
                func.lower(User.username) == credentials.username.lower()
            )
        )
    stored_hash = user.password_hash if user else None
    verified, replacement = verify_password(credentials.password, stored_hash)
    if user is None or not verified:
        raise Problem(401, "INVALID_CREDENTIALS", "用户名或密码错误")

    issued_at = datetime.now(timezone.utc).replace(microsecond=0)
    expires_at = issued_at + timedelta(seconds=get_settings().session_ttl_seconds)
    token = new_session_token(user.id, issued_at, expires_at)
    revoke(db, previous_session)
    if replacement is not None:
        db.execute(
            update(User)
            .where(User.id == user.id, User.password_hash == stored_hash)
            .values(password_hash=replacement)
        )
    db.add(
        UserSession(
            token_hash=digest_session_token(token),
            user_id=user.id,
            expires_at=expires_at,
        )
    )
    db.commit()
    return user, token


def revoke(db: Session, credential: SessionCredential | None) -> None:
    if credential is None:
        return
    statement = (
        update(UserSession)
        .where(
            UserSession.token_hash == credential.digest,
            UserSession.user_id == credential.subject,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=func.now())
    )
    db.execute(statement)
