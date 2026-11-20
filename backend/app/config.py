"""Application settings (contracts.md section 2, "app/main.py"; section 6).

Everything comes from the environment. `app_env` defaults to "production": only an explicit
`APP_ENV=test` mounts the unauthenticated `/api/__test__/*` routes (API-24, PLAT-1a).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Any

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEFAULT_APP_NOW = datetime(2026, 11, 11, 15, 0, 0, tzinfo=UTC)
DEFAULT_DATABASE_URL = "postgresql://l10:l10@localhost:5432/l10"

_DRIVER_SUFFIX = re.compile(r"^(postgres(?:ql)?)(\+[A-Za-z0-9_]+)?://")


def libpq_url(url: str) -> str:
    """Drop any `+driver` part, so the value works with psycopg directly."""
    return _DRIVER_SUFFIX.sub("postgresql://", url, count=1)


def sqlalchemy_url(url: str) -> str:
    """The same database as a SQLAlchemy URL using psycopg 3."""
    return _DRIVER_SUFFIX.sub("postgresql+psycopg://", url, count=1)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    app_env: str = "production"
    database_url: str = DEFAULT_DATABASE_URL
    app_now: datetime = DEFAULT_APP_NOW
    session_secret: str = "dev-only-insecure-session-secret-change-me"
    allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    @field_validator("database_url")
    @classmethod
    def _normalize_database_url(cls, value: str) -> str:
        return libpq_url(value.strip())

    @field_validator("app_now")
    @classmethod
    def _require_aware_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("APP_NOW must include a UTC offset, e.g. 2026-11-11T15:00:00Z")
        return value.astimezone(UTC)

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [o.strip().rstrip("/") for o in value.split(",") if o.strip()]
        return value

    @property
    def is_test(self) -> bool:
        return self.app_env == "test"

    @property
    def sqlalchemy_database_url(self) -> str:
        return sqlalchemy_url(self.database_url)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
