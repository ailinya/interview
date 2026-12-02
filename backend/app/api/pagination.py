from base64 import b64decode, urlsafe_b64encode
from binascii import Error as InvalidBase64
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import Query
from sqlalchemy import tuple_

from app.api.schemas import ResponseModel
from app.core.errors import validation_problem


Cursor = Annotated[str | None, Query(max_length=1024)]
PageLimit = Annotated[int, Query(ge=1, le=100)]
Search = Annotated[str | None, Query(min_length=1, max_length=200)]
FolderFilter = Annotated[UUID | None, Query(alias="folderId")]


class Page[T](ResponseModel):
    items: list[T]
    next_cursor: str | None


def _invalid_cursor():
    return validation_problem(
        [
            {
                "location": "query",
                "field": "cursor",
                "message": "游标无效或筛选条件已变更",
            }
        ]
    )


def paginate(
    db, statement, model, sort_column, *, limit, cursor, scope, descending=False
):
    fingerprint = sha256(repr(scope).encode("utf-8")).digest()
    if cursor is not None:
        try:
            decoded = b64decode(cursor, altchars=b"-_", validate=True)
            if len(decoded) != 48 or decoded[:32] != fingerprint:
                raise _invalid_cursor()
            row_id = UUID(bytes=decoded[32:])
        except (InvalidBase64, ValueError):
            raise _invalid_cursor() from None
        anchor = db.execute(
            statement.with_only_columns(sort_column, model.id).where(model.id == row_id)
        ).one_or_none()
        if anchor is None:
            raise _invalid_cursor()
        row_key = tuple_(sort_column, model.id)
        anchor_key = tuple_(anchor[0], anchor[1])
        statement = statement.where(
            row_key < anchor_key if descending else row_key > anchor_key
        )

    order = (
        (sort_column.desc(), model.id.desc()) if descending else (sort_column, model.id)
    )
    items = list(db.scalars(statement.order_by(*order).limit(limit + 1)))
    next_cursor = None
    if len(items) > limit:
        items.pop()
        next_cursor = urlsafe_b64encode(fingerprint + items[-1].id.bytes).decode(
            "ascii"
        )
    return {"items": items, "next_cursor": next_cursor}


def filter_by_name(statement, column, query: str | None):
    if query is None:
        return statement
    if "\0" in query:
        raise validation_problem(
            [{"location": "query", "field": "q", "message": "搜索不能包含空字符"}]
        )
    return statement.where(column.icontains(query, autoescape=True))
