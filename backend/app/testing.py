"""Test-only routes (contracts.md section 4, "Test-only"; INT-4).

They are unauthenticated by design, so create_app calls `register` ONLY when APP_ENV=test (API-24), and
docker-compose.yml never sets that (PLAT-1a).

The routes are added to the app itself (not through `include_router`), so they appear as plain routes in
`app.routes`, which is what API-24 inspects.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy.orm import Session

from . import clock, seed
from .broadcast import Broadcaster
from .config import Settings
from .db import get_db

PREFIX = "/api/__test__"
MAX_ADVANCE_SECONDS = 10 * 366 * 24 * 3600

DB = Annotated[Session, Depends(get_db)]


class ResetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    now: AwareDatetime | None = None


class ClockBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    now: AwareDatetime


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
        seed.reset(db, seed.load_seed_file(), now)
        db.commit()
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
