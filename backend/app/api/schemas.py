from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel)


class ResponseModel(BaseModel):
    model_config = ConfigDict(
        from_attributes=True, alias_generator=to_camel, populate_by_name=True
    )


def without_nul(value: str) -> str:
    if "\0" in value:
        raise ValueError("字段不能包含空字符")
    return value


Name = Annotated[
    str, Field(min_length=1, max_length=120, pattern=r"\S"), AfterValidator(without_nul)
]
Description = Annotated[str, Field(max_length=2000), AfterValidator(without_nul)]


class TimestampedResponse(ResponseModel):
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        return value.astimezone(timezone.utc)
