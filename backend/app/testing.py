"""Test-only routes (contracts.md section 4, "Test-only"; INT-4).

They are unauthenticated by design, so create_app calls `register` ONLY when APP_ENV=test (API-24), and
docker-compose.yml never sets that (PLAT-1a).

The routes are added to the app itself (not through `include_router`), so they appear as plain routes in
`app.routes`, which is what API-24 inspects.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, field_validator
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from . import clock, seed
from .broadcast import Broadcaster
from .config import Settings
from .db import get_db

PREFIX = "/api/__test__"
MAX_ADVANCE_SECONDS = 10 * 366 * 24 * 3600

log = logging.getLogger(__name__)

# The reset TRUNCATEs every table, which needs an ACCESS EXCLUSIVE lock on each. A request still in flight
# (e.g. from the previous test's browser) holds shared locks and may take them in another order, so the
# reset can deadlock with it (Postgres then aborts one side) or wait behind it. The reset therefore bounds
# its lock wait and retries a few times on a deadlock or lock timeout instead of answering 500.
RESET_ATTEMPTS = 6
RESET_LOCK_TIMEOUT = "3s"
RETRYABLE_SQLSTATES = frozenset({"40P01", "55P03", "40001"})  # deadlock, lock_not_available, serialization

DB = Annotated[Session, Depends(get_db)]


# The test clock accepts only sane instants: an anchor near datetime.min/max would make clock.now() and
# the company-time week math overflow, so every clock-reading route would answer 500 until the next reset
# (security audit run-1 hardening).
EARLIEST_TEST_NOW = datetime(2000, 1, 1, tzinfo=UTC)
LATEST_TEST_NOW = datetime(2100, 1, 1, tzinfo=UTC)


def _bounded_now(value: datetime | None) -> datetime | None:
    if value is not None and not EARLIEST_TEST_NOW <= value <= LATEST_TEST_NOW:
        raise ValueError("now must be between 2000-01-01T00:00:00Z and 2100-01-01T00:00:00Z")
    return value


class ResetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    now: AwareDatetime | None = None

    @field_validator("now")
    @classmethod
    def _now_in_range(cls, value: datetime | None) -> datetime | None:
        return _bounded_now(value)


class ClockBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    now: AwareDatetime

    @field_validator("now")
    @classmethod
    def _now_in_range(cls, value: datetime | None) -> datetime | None:
        return _bounded_now(value)


class AdvanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seconds: StrictInt = Field(ge=0, le=MAX_ADVANCE_SECONDS)


class NowOut(BaseModel):
    now: str


def _broadcaster(request: Request) -> Broadcaster:
    b: Broadcaster = request.app.state.broadcaster
    return b


def _settings(request: Request) -> Settings:
    s: Settings = request.app.state.settings
    return s


def register(app: FastAPI) -> None:
    """Add the test-only routes to `app`. Only create_app calls this, and only when APP_ENV=test."""
    _opts: dict[str, Any] = {"tags": ["test-only"], "include_in_schema": False}

    @app.post(PREFIX + "/reset", status_code=204, **_opts)
    def reset(request: Request, db: DB, body: ResetBody | None = None) -> Response:
        """Reload the seed (sessions cleared) and pin the clock to `now` (default APP_NOW)."""
        now: datetime = body.now if body is not None and body.now is not None else _settings(request).app_now
        data = seed.load_seed_file()
        for attempt in range(1, RESET_ATTEMPTS + 1):
            try:
                db.execute(text(f"SET LOCAL lock_timeout = '{RESET_LOCK_TIMEOUT}'"))
                seed.reset(db, data, now)
                db.commit()
                break
            except DBAPIError as exc:
                db.rollback()
                sqlstate = getattr(exc.orig, "sqlstate", None)
                if sqlstate not in RETRYABLE_SQLSTATES or attempt == RESET_ATTEMPTS:
                    raise
                log.warning("test reset attempt %d hit %s; retrying", attempt, sqlstate)
                time.sleep(0.05 * attempt)
        broadcaster = _broadcaster(request)
        broadcaster.reset()
        broadcaster.time_sync(now)
        return Response(status_code=204)

    @app.post(PREFIX + "/clock", **_opts)
    def set_clock(request: Request, body: ClockBody, db: DB) -> NowOut:
        now = clock.anchor(db, body.now)
        db.commit()
        _broadcaster(request).time_sync(now)
        return NowOut(now=clock.format_ts(now))

    @app.post(PREFIX + "/clock/advance", **_opts)
    def advance_clock(request: Request, body: AdvanceBody, db: DB) -> NowOut:
        now = clock.advance(db, body.seconds)
        db.commit()
        _broadcaster(request).time_sync(now)
        return NowOut(now=clock.format_ts(now))
