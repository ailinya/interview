from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.pagination import filter_by_name, paginate
from app.core.errors import Problem, resource_not_found
from app.modules.documents.models import Document
from app.modules.knowledge_base.models import Folder, KnowledgeBase
from app.modules.knowledge_base.schemas import (
    FolderCreate,
    KnowledgeBaseCreate,
    KnowledgeBasePatch,
)


def get_base(
    db: Session, owner_id: UUID, base_id: UUID, *, lock=False
) -> KnowledgeBase:
    statement = select(KnowledgeBase).where(
        KnowledgeBase.id == base_id, KnowledgeBase.owner_id == owner_id
    )
    base = db.scalar(statement.with_for_update() if lock else statement)
    if base is None:
        raise resource_not_found()
    return base


def get_folder(
    db: Session,
    base_id: UUID,
    folder_id: UUID,
    *,
    related=False,
    lock=False,
) -> Folder:
    statement = select(Folder).where(
        Folder.knowledge_base_id == base_id, Folder.id == folder_id
    )
    folder = db.scalar(statement.with_for_update() if lock else statement)
    if folder is None:
        if related:
            raise Problem(
                404, "RELATED_RESOURCE_NOT_FOUND", "关联资源不存在或当前账号不可见"
            )
        raise resource_not_found()
    return folder


def _commit(db: Session, *, deleting=False, creating_folder=False) -> None:
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        sqlstate = getattr(error.orig, "sqlstate", None)
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        if constraint in ("uq_knowledge_bases_owner_name", "uq_folders_sibling_name"):
            raise Problem(409, "NAME_CONFLICT", "同一命名范围内已存在该名称") from None
        if sqlstate == "23503" and deleting:
            raise Problem(409, "CONTAINER_NOT_EMPTY", "容器内仍有可见资源") from None
        if sqlstate == "23503" and creating_folder:
            if constraint == "fk_folders_parent_in_base":
                raise Problem(
                    404, "RELATED_RESOURCE_NOT_FOUND", "关联资源不存在或当前账号不可见"
                ) from None
            raise resource_not_found() from None
        raise


def list_bases(
    db: Session, owner_id: UUID, limit: int, cursor: str | None, query: str | None
):
    statement = select(KnowledgeBase).where(KnowledgeBase.owner_id == owner_id)
    statement = filter_by_name(statement, KnowledgeBase.name, query)
    return paginate(
        db,
        statement,
        KnowledgeBase,
        KnowledgeBase.created_at,
        limit=limit,
        cursor=cursor,
        scope=("bases", owner_id, query),
        descending=True,
    )


def create_base(
    db: Session, owner_id: UUID, payload: KnowledgeBaseCreate
) -> KnowledgeBase:
    base = KnowledgeBase(
        owner_id=owner_id, name=payload.name, description=payload.description
    )
    db.add(base)
    _commit(db)
    return base


def update_base(
    db: Session, owner_id: UUID, base_id: UUID, payload: KnowledgeBasePatch
) -> KnowledgeBase:
    base = get_base(db, owner_id, base_id, lock=True)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(base, field, value)
    _commit(db)
    return base


def delete_base(db: Session, owner_id: UUID, base_id: UUID) -> None:
    db.delete(get_base(db, owner_id, base_id, lock=True))
    _commit(db, deleting=True)


def list_contents(
    db: Session,
    owner_id: UUID,
    base_id: UUID,
    folder_id: UUID | None,
    limit: int,
    cursor: str | None,
    query: str | None,
    *,
    documents: bool = False,
):
    get_base(db, owner_id, base_id)
    if folder_id is not None:
        get_folder(db, base_id, folder_id, related=True)
    model, parent_column = (
        (Document, Document.folder_id)
        if documents
        else (Folder, Folder.parent_folder_id)
    )
    statement = select(model).where(
        model.knowledge_base_id == base_id, parent_column == folder_id
    )
    statement = filter_by_name(statement, model.name, query)
    return paginate(
        db,
        statement,
        model,
        model.name,
        limit=limit,
        cursor=cursor,
        scope=(model.__tablename__, owner_id, base_id, folder_id, query),
    )


def create_folder(
    db: Session, owner_id: UUID, base_id: UUID, payload: FolderCreate
) -> Folder:
    get_base(db, owner_id, base_id)
    if payload.parent_folder_id is not None:
        get_folder(db, base_id, payload.parent_folder_id, related=True)
    folder = Folder(
        knowledge_base_id=base_id,
        parent_folder_id=payload.parent_folder_id,
        name=payload.name,
    )
    db.add(folder)
    _commit(db, creating_folder=True)
    return folder


def rename_folder(
    db: Session, owner_id: UUID, base_id: UUID, folder_id: UUID, name: str
) -> Folder:
    get_base(db, owner_id, base_id)
    folder = get_folder(db, base_id, folder_id, lock=True)
    folder.name = name
    _commit(db)
    return folder


def delete_folder(db: Session, owner_id: UUID, base_id: UUID, folder_id: UUID) -> None:
    get_base(db, owner_id, base_id)
    db.delete(get_folder(db, base_id, folder_id, lock=True))
    _commit(db, deleting=True)
