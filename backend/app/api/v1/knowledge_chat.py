from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Response

from app.api.dependencies import CurrentUser, Database
from app.api.idempotency import IdempotencyKey
from app.api.pagination import Cursor, Page, PageLimit
from app.core.security import require_same_origin
from app.modules.knowledge_chat import service
from app.modules.knowledge_chat.schemas import (
    ChatSessionCreate,
    ChatSessionResponse,
    ChatTurnCreate,
    ChatTurnResponse,
)


def prevent_private_cache(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/knowledge-chat/sessions",
    tags=["引用问答"],
    dependencies=[Depends(prevent_private_cache)],
)
origin_required = [Depends(require_same_origin)]
SessionId = Annotated[UUID, Path(alias="sessionId")]
TurnId = Annotated[UUID, Path(alias="turnId")]


@router.get("", response_model=Page[ChatSessionResponse], operation_id="listChatSessions")
def list_sessions(db: Database, user: CurrentUser, cursor: Cursor = None, limit: PageLimit = 20):
    return service.list_sessions(db, user.id, limit=limit, cursor=cursor)


@router.post(
    "",
    response_model=ChatSessionResponse,
    operation_id="createChatSession",
    status_code=201,
    dependencies=origin_required,
)
def create_session(body: ChatSessionCreate, response: Response, db: Database, user: CurrentUser):
    session = service.create_session(db, user.id, body.title)
    response.headers["Location"] = f"/api/v1/knowledge-chat/sessions/{session.id}"
    return session


@router.get(
    "/{sessionId}", response_model=ChatSessionResponse, operation_id="getChatSession",
)
def get_session(session_id: SessionId, db: Database, user: CurrentUser):
    return service.get_session(db, user.id, session_id)


@router.delete(
    "/{sessionId}", status_code=204, operation_id="deleteChatSession",
    dependencies=origin_required,
)
def delete_session(session_id: SessionId, db: Database, user: CurrentUser):
    service.delete_session(db, user.id, session_id)


@router.get(
    "/{sessionId}/turns", response_model=Page[ChatTurnResponse], operation_id="listChatTurns",
)
def list_turns(
    session_id: SessionId, db: Database, user: CurrentUser, cursor: Cursor = None,
    limit: PageLimit = 20,
):
    return service.list_turns(db, user.id, session_id, limit=limit, cursor=cursor)


@router.post(
    "/{sessionId}/turns",
    response_model=ChatTurnResponse,
    status_code=202,
    operation_id="submitChatTurn",
    dependencies=origin_required,
)
def submit_turn(
    session_id: SessionId, body: ChatTurnCreate, key: IdempotencyKey, response: Response,
    db: Database, user: CurrentUser,
):
    result = service.submit_turn(db, user.id, session_id, body, key)
    response.headers["Location"] = f"/api/v1/knowledge-chat/sessions/{session_id}/turns/{result['id']}"
    return result


@router.get(
    "/{sessionId}/turns/{turnId}", response_model=ChatTurnResponse, operation_id="getChatTurn",
)
def get_turn(session_id: SessionId, turn_id: TurnId, db: Database, user: CurrentUser):
    return service.get_turn(db, user.id, session_id, turn_id)


@router.post(
    "/{sessionId}/turns/{turnId}/retry",
    response_model=ChatTurnResponse,
    status_code=202,
    operation_id="retryChatTurn",
    dependencies=origin_required,
)
def retry_turn(
    session_id: SessionId, turn_id: TurnId, key: IdempotencyKey, response: Response,
    db: Database, user: CurrentUser,
):
    result = service.retry_turn(db, user.id, session_id, turn_id, key)
    response.headers["Location"] = f"/api/v1/knowledge-chat/sessions/{session_id}/turns/{turn_id}"
    return result
