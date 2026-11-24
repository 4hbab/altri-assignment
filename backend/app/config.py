"""Application settings (contracts.md section 2, "app/main.py"; section 6).

Everything comes from the environment. `app_env` defaults to "production": only an explicit
`APP_ENV=test` mounts the unauthenticated `/api/__test__/*` routes (API-24, PLAT-1a).

`APP_NOW` is a UTC instant (requirements.md section 2). A value with an offset (`Z`, `+01:00`) is converted
to UTC; a naive value (`2026-11-11T15:00:00`, no offset) is taken to be UTC, never local time.

`allowed_origins` is the exact-match list of browser origins allowed to make state-changing requests
(INT-14, CSRF) and to open the WebSocket. The defaults cover the compose stack (:3000) and the test and
native stacks (:3001), on both `localhost` and `127.0.0.1`.

`session_secret` is accepted for compatibility with the contract's Settings fields but is unused: sessions
are random server-side ids (sessions table), so there is nothing to sign.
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
# The compose stack's public origin only. The test and native stacks (port 3001) set ALLOWED_ORIGINS
# themselves, so a deployment that forgets it does not also trust the test port (fail closed).
DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)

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
    session_secret: str | None = None  # unused; see the module docstring
    # The stack is plain http on localhost, so the session cookie has no Secure flag unless this is set
    # (behind HTTPS).
    session_cookie_secure: bool = False
    allowed_origins: Annotated[list[str], NoDecode] = list(DEFAULT_ALLOWED_ORIGINS)

    @field_validator("database_url")
    @classmethod
    def _normalize_database_url(cls, value: str) -> str:
        return libpq_url(value.strip())

    @field_validator("app_now")
    @classmethod
    def _as_utc(cls, value: datetime) -> datetime:
        """APP_NOW is defined as UTC: a naive value is UTC; an aware one is converted to UTC."""
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=UTC)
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
