from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from app.api.schemas import Name, RequestModel, ResponseModel


class Registration(RequestModel):
    username: Annotated[
        str, Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    ]
    password: Annotated[str, Field(min_length=8, max_length=256, repr=False)]
    display_name: Name = Field(default_factory=str)


class Login(RequestModel):
    username: Annotated[str, Field(min_length=1, max_length=64)]
    password: Annotated[str, Field(min_length=1, max_length=256, repr=False)]


class PublicUser(ResponseModel):
    id: UUID
    username: str
    display_name: str
    avatar_url: str | None


class LoginResponse(ResponseModel):
    access_token: str = Field(repr=False)
    token_type: Literal["Bearer"]
    user: PublicUser
