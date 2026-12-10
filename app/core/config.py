from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent

_WEAK_KEYS = {
    "",
    "replace-with-a-long-random-secret-key-at-least-50-chars",
    "replace-with-dedicated-hmac-signing-key",
    "secret",
    "changeme",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "RESERVED CATEGORY JANTA PARTY"
    APP_TAGLINE: str = "EWS • OBC • SC • ST"
    APP_ENV: str = "development"
    APP_DEBUG: bool = True

    SECRET_KEY: str = "dev-only-ephemeral-secret-key-change-in-production-9f8e7d6c"
    CARD_SIGNING_KEY: str = "dev-only-card-signing-key-change-in-production-4a3b2c1d"

    ALLOWED_HOSTS: str = "localhost,127.0.0.1,testserver"
    CORS_ORIGINS: str = "http://localhost:8000,http://127.0.0.1:8000"

    DATABASE_URL: str = ""
    POSTGRES_DB: str = "rcjp_db"
    POSTGRES_USER: str = "rcjp_user"
    POSTGRES_PASSWORD: str = ""
    POSTGRES_HOST: str = "db"
    POSTGRES_PORT: int = 5432

    REDIS_URL: str = "redis://redis:6379/0"
    CELERY_BROKER_URL: str = "redis://redis:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://redis:6379/1"
    CELERY_TASK_ALWAYS_EAGER: bool = True

    UPLOAD_DIR: Path = BASE_DIR / "var" / "uploads"
    MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024  # 5 MB
    SESSION_MAX_AGE_SECONDS: int = 60 * 60 * 24 * 7  # 7 days

    # LangGraph AI & Model Provider Configuration
    AI_ENABLED: bool = True
    AI_PRIMARY_PROVIDER: str = "gemini"
    AI_FALLBACK_PROVIDER: str = "openai"
    AI_CHAT_MODEL_GEMINI: str = "gemini-3.5-flash-lite"
    AI_COMPLEX_MODEL_GEMINI: str = "gemini-3.5-flash"
    AI_EMBEDDING_MODEL_GEMINI: str = "models/gemini-embedding-001"
    AI_CHAT_MODEL_OPENAI: str = "gpt-4o-mini"
    AI_COMPLEX_MODEL_OPENAI: str = "gpt-4o"
    AI_EMBEDDING_MODEL_OPENAI: str = "text-embedding-3-small"
    GEMINI_API_KEY: str = ""
    GOOGLE_API_KEY: str = ""
    OPENAI_API_KEY: str = ""
    AI_REQUEST_TIMEOUT_SECONDS: int = 30
    AI_MAX_RETRIES: int = 2
    AI_DAILY_BUDGET_USD: float = 10.0

    @field_validator("APP_ENV")
    @classmethod
    def validate_env(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be one of: development, test, production")
        return val

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def allowed_hosts_list(self) -> List[str]:
        return [h.strip() for h in self.ALLOWED_HOSTS.split(",") if h.strip()]

    @property
    def sqlalchemy_database_uri(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        if self.is_production or (self.POSTGRES_PASSWORD and os.getenv("USE_POSTGRES") == "1"):
            return (
                f"postgresql+psycopg2://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
                f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
            )
        return f"sqlite:///{(BASE_DIR / 'rcjp.db').as_posix()}"

    def assert_production_safety(self) -> None:
        if self.is_production:
            if self.SECRET_KEY in _WEAK_KEYS or len(self.SECRET_KEY) < 32:
                raise ValueError("Production SECRET_KEY must be a strong key (>= 32 chars).")
            if self.CARD_SIGNING_KEY in _WEAK_KEYS or len(self.CARD_SIGNING_KEY) < 32:
                raise ValueError("Production CARD_SIGNING_KEY must be a strong key (>= 32 chars).")
            if self.APP_DEBUG:
                raise ValueError("APP_DEBUG must be False in production.")


@lru_cache()
def get_settings() -> Settings:
    settings = Settings()
    settings.assert_production_safety()
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    return settings
