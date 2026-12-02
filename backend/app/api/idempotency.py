from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from typing import Annotated
from uuid import UUID

from fastapi import Header
from sqlalchemy import DateTime, ForeignKey, JSON, String, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.errors import Problem
from app.infrastructure.database.base import Base


IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    ),
]


class RequestIdempotency(Base):
    __tablename__ = "request_idempotency"

    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    operation: Mapped[str] = mapped_column(String(80), primary_key=True)
    resource: Mapped[str] = mapped_column(String(128), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


def request_fingerprint(payload: dict) -> str:
    canonical = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return sha256(canonical.encode()).hexdigest()


def find_replay(
    db: Session,
    owner_id: UUID,
    operation: str,
    resource: str,
    key: str,
    fingerprint: str,
) -> dict | None:
    scope = (owner_id, operation, resource, key)
    lock_id = int.from_bytes(
        sha256(repr(scope).encode()).digest()[:8], "big", signed=True
    )
    db.execute(select(func.pg_advisory_xact_lock(lock_id)))
    record = db.get(RequestIdempotency, scope)
    if record is None:
        return None
    if record.expires_at <= datetime.now(timezone.utc):
        db.delete(record)
        db.flush()
        return None
    if record.fingerprint != fingerprint:
        raise Problem(409, "IDEMPOTENCY_CONFLICT", "该幂等键已用于不同的请求")
    return record.response


def save_replay(
    db: Session,
    owner_id: UUID,
    operation: str,
    resource: str,
    key: str,
    fingerprint: str,
    response: dict,
) -> None:
    db.add(
        RequestIdempotency(
            owner_id=owner_id,
            operation=operation,
            resource=resource,
            key=key,
            fingerprint=fingerprint,
            response=response,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=24, minutes=1),
        )
    )
