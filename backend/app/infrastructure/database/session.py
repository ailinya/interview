from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import database_unavailable


@lru_cache
def get_engine(database_url: str):
    return create_engine(database_url, pool_pre_ping=True, hide_parameters=True)


def get_database():
    database_url = get_settings().database_url
    if not database_url:
        raise database_unavailable()
    with Session(get_engine(database_url), expire_on_commit=False) as session:
        yield session
