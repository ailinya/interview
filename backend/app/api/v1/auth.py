from fastapi import APIRouter, Depends, Response

from app.api.dependencies import (
    CurrentUser,
    Database,
    ExpectedUserId,
    OptionalSession,
    require_expected_user,
)
from app.core.security import require_same_origin
from app.modules.auth import service
from app.modules.auth.schemas import Login, LoginResponse, PublicUser, Registration


router = APIRouter(prefix="/auth", tags=["账号与会话"])
origin_required = [Depends(require_same_origin)]


@router.post(
    "/register",
    status_code=201,
    response_model=PublicUser,
    operation_id="registerUser",
    dependencies=origin_required,
)
def register(payload: Registration, db: Database):
    return service.register(db, payload)


@router.post(
    "/login",
    response_model=LoginResponse,
    operation_id="loginUser",
    dependencies=origin_required,
    openapi_extra={"security": [{}]},
)
def login(
    payload: Login, response: Response, db: Database, previous_session: OptionalSession
):
    user, token = service.login(db, payload, previous_session)
    response.headers["Cache-Control"] = "no-store"
    return {"accessToken": token, "tokenType": "Bearer", "user": user}


@router.get("/me", response_model=PublicUser, operation_id="getCurrentUser")
def get_current_user(response: Response, user: CurrentUser):
    response.headers["Cache-Control"] = "no-store"
    return user


@router.post(
    "/logout",
    status_code=204,
    operation_id="logoutUser",
    dependencies=origin_required,
    openapi_extra={"security": [{}]},
)
def logout(
    response: Response,
    db: Database,
    credential: OptionalSession,
    expected_user_id: ExpectedUserId = None,
):
    if credential is not None and expected_user_id is not None:
        require_expected_user(
            service.find_session_user(db, credential), expected_user_id
        )
    service.revoke(db, credential)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
