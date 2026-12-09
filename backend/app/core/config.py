from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str | None = Field(default=None, repr=False)
    app_origin: AnyHttpUrl | None = None
    session_secret: SecretStr | None = None
    session_ttl_seconds: int = Field(default=7 * 24 * 60 * 60, gt=0)
    redis_url: str | None = Field(default=None, repr=False)
    celery_broker_url: str | None = Field(default=None, repr=False)
    rustfs_endpoint: AnyHttpUrl | None = None
    rustfs_public_endpoint: AnyHttpUrl | None = None
    rustfs_access_key: SecretStr | None = None
    rustfs_secret_key: SecretStr | None = None
    rustfs_bucket: str | None = None
    rustfs_region: str = "us-east-1"
    document_max_bytes: int = Field(default=100 * 1024**2, gt=0)
    document_url_ttl_seconds: int = Field(default=300, gt=0, le=900)
    mineru_api_base: AnyHttpUrl = AnyHttpUrl("https://mineru.net")
    mineru_api_token: SecretStr | None = None
    elasticsearch_url: AnyHttpUrl | None = None
    dashscope_api_key: SecretStr | None = None
    dashscope_base_url: AnyHttpUrl = AnyHttpUrl("https://dashscope.aliyuncs.com/api/v1")
    dashscope_openai_base_url: AnyHttpUrl = AnyHttpUrl(
        "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    qwen_chat_model: str = "qwen-plus"
    dashscope_asr_ws_url: str = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
    dashscope_asr_model: str = "fun-asr-realtime"
    qwen_video_model: str = "qwen3.8-omni-flash"
    video_max_seconds: int = Field(default=3600, ge=2, le=7200)
    embedding_model: str = "text-embedding-v4"
    embedding_dimensions: int = Field(default=1024, gt=0, le=2048)
    rerank_model: str = "qwen3-rerank"
    web_search_base_url: AnyHttpUrl = AnyHttpUrl("https://api.bocha.cn")
    web_search_api_key: SecretStr | None = None
    bocha_api_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
