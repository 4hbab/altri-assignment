"""The application clock (INT-4).

now = base_instant + (wall - wall_anchor), where (base_instant, wall_anchor) is the single `app_clock` row.
Because the anchor lives in the database, every API process and every restart agree on "now", and a
meeting's timer survives an API restart (API-21b). The seed (`--anchor-clock`, `--reset`) and the test-only
endpoints move the anchor; nothing else does.

`wall_now()` is the ONLY place in the backend that reads the real system clock. Business code takes "now"
from `now(session)` (or has it passed in) and never calls datetime.now() itself.

Formatting helpers live here too, so every JSON timestamp is rendered the same way (contracts.md section 1):
record timestamps at second precision, `server_now` and `GET /api/clock` at millisecond precision.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .models import AppClock

CLOCK_ROW_ID = 1


class ClockNotAnchoredError(RuntimeError):
    """The app_clock row is missing: run `python -m app.seed` (or the compose `seed` service)."""


def wall_now() -> datetime:
    """The real wall-clock time, UTC-aware. Only the anchor arithmetic below may use it."""
    return datetime.now(UTC)


def _require_aware(value: datetime, what: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware")
    return value.astimezone(UTC)


def project(base_instant: datetime, wall_anchor: datetime, wall: datetime) -> datetime:
    """Pure: the app time at wall-clock instant `wall` for the given anchor."""
    base = _require_aware(base_instant, "base_instant")
    anchor = _require_aware(wall_anchor, "wall_anchor")
    return base + (_require_aware(wall, "wall") - anchor)


def now(session: Session, wall: datetime | None = None) -> datetime:
    """The current application time (UTC-aware, microsecond precision), at wall-clock instant `wall`
    (default: read the wall clock now)."""
    row = session.execute(
        select(AppClock.base_instant, AppClock.wall_anchor).where(AppClock.id == CLOCK_ROW_ID)
    ).one_or_none()
    if row is None:
        raise ClockNotAnchoredError("app_clock has no row; run `python -m app.seed`")
    return project(row.base_instant, row.wall_anchor, wall_now() if wall is None else wall)


def anchor(session: Session, instant: datetime, wall: datetime | None = None) -> datetime:
    """Pin the clock: from wall-clock instant `wall` (default: now) on, now() == instant + (wall' - wall).
    Upserts the single row. The caller commits."""
    instant = _require_aware(instant, "instant")
    wall = wall_now() if wall is None else _require_aware(wall, "wall")
    stmt = insert(AppClock).values(id=CLOCK_ROW_ID, base_instant=instant, wall_anchor=wall)
    stmt = stmt.on_conflict_do_update(
        index_elements=[AppClock.id],
        set_={"base_instant": stmt.excluded.base_instant, "wall_anchor": stmt.excluded.wall_anchor},
    )
    session.execute(stmt)
    return instant


def ensure_anchored(session: Session, instant: datetime) -> bool:
    """Create the anchor at `instant` only if there is none (a plain seed keeps a running clock, DB-09d).
    Returns True when a row was created. The caller commits."""
    instant = _require_aware(instant, "instant")
    stmt = (
        insert(AppClock)
        .values(id=CLOCK_ROW_ID, base_instant=instant, wall_anchor=wall_now())
        .on_conflict_do_nothing(index_elements=[AppClock.id])
        .returning(AppClock.id)
    )
    return session.execute(stmt).first() is not None


def advance(session: Session, seconds: int) -> datetime:
    """Move the clock forward by `seconds` (test-only endpoint). Returns the new now. The caller commits."""
    if seconds < 0:
        raise ValueError("seconds must be >= 0")
    # Lock the row so two concurrent advances add up instead of one overwriting the other.
    session.execute(select(AppClock.id).where(AppClock.id == CLOCK_ROW_ID).with_for_update())
    # One wall-clock reading for both the projection and the new anchor: with two readings, the time
    # between them would be lost, and readers that saw now() in that gap would see it move backwards.
    wall = wall_now()
    target = now(session, wall) + timedelta(seconds=seconds)
    return anchor(session, target, wall)


# ------------------------------------------------------------------------------------------ formatting


def truncate_to_seconds(value: datetime) -> datetime:
    """Stored record timestamps are whole seconds (contracts.md section 1), so ties are decided by the
    documented tie-breaks rather than by microseconds."""
    return _require_aware(value, "timestamp").replace(microsecond=0)


def format_ts(value: datetime) -> str:
    """`2026-11-11T15:00:00Z`: record timestamps in JSON (second precision, truncated)."""
    return _require_aware(value, "timestamp").strftime("%Y-%m-%dT%H:%M:%SZ")


def format_ts_ms(value: datetime) -> str:
    """`2026-11-11T15:00:00.123Z`: `server_now` and `GET /api/clock` (millisecond precision, truncated)."""
    v = _require_aware(value, "timestamp")
    return v.strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}Z"


def parse_ts(value: str) -> datetime:
    """Parse an ISO 8601 instant that carries an offset (`Z` or `+hh:mm`); naive input is rejected."""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00") if value.endswith("Z") else value)
    return _require_aware(parsed, "timestamp")
