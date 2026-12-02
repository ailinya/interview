from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Response

from app.api.dependencies import CurrentUser, Database
from app.api.pagination import Cursor, FolderFilter, Page, PageLimit, Search
from app.core.security import require_same_origin
from app.modules.knowledge_base import service
from app.modules.knowledge_base.schemas import (
    DocumentResponse,
    FolderCreate,
    FolderRename,
    FolderResponse,
    KnowledgeBaseCreate,
    KnowledgeBasePatch,
    KnowledgeBaseResponse,
)


def prevent_private_cache(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/knowledge-bases",
    tags=["知识库与目录"],
    dependencies=[Depends(prevent_private_cache)],
)
origin_required = [Depends(require_same_origin)]
BaseId = Annotated[UUID, Path(alias="knowledgeBaseId")]
FolderId = Annotated[UUID, Path(alias="folderId")]


@router.get(
    "", response_model=Page[KnowledgeBaseResponse], operation_id="listKnowledgeBases"
)
def list_knowledge_bases(
    db: Database,
    user: CurrentUser,
    cursor: Cursor = None,
    limit: PageLimit = 20,
    q: Search = None,
):
    return service.list_bases(db, user.id, limit, cursor, q)


@router.post(
    "",
    status_code=201,
    response_model=KnowledgeBaseResponse,
    operation_id="createKnowledgeBase",
    dependencies=origin_required,
)
def create_knowledge_base(
    payload: KnowledgeBaseCreate, response: Response, db: Database, user: CurrentUser
):
    base = service.create_base(db, user.id, payload)
    response.headers["Location"] = f"/api/v1/knowledge-bases/{base.id}"
    return base


@router.get(
    "/{knowledgeBaseId}",
    response_model=KnowledgeBaseResponse,
    operation_id="getKnowledgeBase",
)
def get_knowledge_base(base_id: BaseId, db: Database, user: CurrentUser):
    return service.get_base(db, user.id, base_id)


@router.patch(
    "/{knowledgeBaseId}",
    response_model=KnowledgeBaseResponse,
    operation_id="updateKnowledgeBase",
    dependencies=origin_required,
)
def update_knowledge_base(
    base_id: BaseId, payload: KnowledgeBasePatch, db: Database, user: CurrentUser
):
    return service.update_base(db, user.id, base_id, payload)


@router.delete(
    "/{knowledgeBaseId}",
    status_code=204,
    operation_id="deleteKnowledgeBase",
    dependencies=origin_required,
)
def delete_knowledge_base(base_id: BaseId, db: Database, user: CurrentUser):
    service.delete_base(db, user.id, base_id)


@router.get(
    "/{knowledgeBaseId}/folders",
    response_model=Page[FolderResponse],
    operation_id="listFolders",
)
def list_folders(
    base_id: BaseId,
    db: Database,
    user: CurrentUser,
    folder_id: FolderFilter = None,
    cursor: Cursor = None,
    limit: PageLimit = 20,
    q: Search = None,
):
    return service.list_contents(db, user.id, base_id, folder_id, limit, cursor, q)


@router.post(
    "/{knowledgeBaseId}/folders",
    status_code=201,
    response_model=FolderResponse,
    operation_id="createFolder",
    dependencies=origin_required,
)
def create_folder(
    base_id: BaseId,
    payload: FolderCreate,
    response: Response,
    db: Database,
    user: CurrentUser,
):
    folder = service.create_folder(db, user.id, base_id, payload)
    response.headers["Location"] = (
        f"/api/v1/knowledge-bases/{base_id}/folders/{folder.id}"
    )
    return folder


@router.get(
    "/{knowledgeBaseId}/folders/{folderId}",
    response_model=FolderResponse,
    operation_id="getFolder",
)
def get_folder(base_id: BaseId, folder_id: FolderId, db: Database, user: CurrentUser):
    service.get_base(db, user.id, base_id)
    return service.get_folder(db, base_id, folder_id)


@router.patch(
    "/{knowledgeBaseId}/folders/{folderId}",
    response_model=FolderResponse,
    operation_id="renameFolder",
    dependencies=origin_required,
)
def rename_folder(
    base_id: BaseId,
    folder_id: FolderId,
    payload: FolderRename,
    db: Database,
    user: CurrentUser,
):
    return service.rename_folder(db, user.id, base_id, folder_id, payload.name)


@router.delete(
    "/{knowledgeBaseId}/folders/{folderId}",
    status_code=204,
    operation_id="deleteFolder",
    dependencies=origin_required,
)
def delete_folder(
    base_id: BaseId, folder_id: FolderId, db: Database, user: CurrentUser
):
    service.delete_folder(db, user.id, base_id, folder_id)


@router.get(
    "/{knowledgeBaseId}/documents",
    response_model=Page[DocumentResponse],
    operation_id="listDocuments",
)
def list_documents(
    base_id: BaseId,
    db: Database,
    user: CurrentUser,
    folder_id: FolderFilter = None,
    cursor: Cursor = None,
    limit: PageLimit = 20,
    q: Search = None,
):
    return service.list_contents(
        db, user.id, base_id, folder_id, limit, cursor, q, documents=True
    )
