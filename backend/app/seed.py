"""Load seed.json into the database (PLAT-2, INT-4; contracts.md section 2 "app/seed.py").

    python -m app.seed                 load the seed into a database that does not hold it yet; a seeded
                                       database is left untouched, so a rerun is safe (DB-09) and never
                                       resurrects rows a user deleted, e.g. a cleared score (DB-09f).
                                       Creates the clock anchor at APP_NOW only if there is none (DB-09d).
    python -m app.seed --anchor-clock  what the compose `seed` service runs on every `up`: loads the seed into
                                       an empty database, then re-anchors the clock to APP_NOW. A database
                                       that already holds the seed is left untouched apart from the clock
                                       (DB-09e).
    python -m app.seed --reset         truncate every table (sessions included, so everyone signs in again),
                                       reload the seed exactly and re-anchor the clock to APP_NOW (DB-09c).

Seed ids are kept. Numbers go through Decimal(str(v)) so `3.0` and `4.5` are stored exactly.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from . import clock
from .config import Settings
from .db import make_engine, make_session_factory
from .domain.agenda import AGENDA, SECTIONS
from .domain.time import COMPANY_TZ
from .models import TABLE_LOAD_ORDER, Base, Company

# A seeded (ended) meeting is put in Conclude, which starts after the sections before it (MT-1 agenda).
_CONCLUDE_OFFSET = timedelta(minutes=sum(minutes for _, _, minutes in AGENDA[: SECTIONS.index("conclude")]))

Rows = dict[str, list[dict[str, Any]]]  # table name -> rows

# A reset (TRUNCATE) next to a running API: wait at most RESET_LOCK_TIMEOUT for each table lock, and retry
# a lock timeout or a deadlock with an in-flight request instead of failing (test reset, report --reseed).
RESET_ATTEMPTS = 6
RESET_LOCK_TIMEOUT = "3s"
RETRYABLE_SQLSTATES = frozenset({"40P01", "55P03", "40001"})  # deadlock, lock_not_available, serialization


def seed_path() -> Path:
    """SEED_PATH, else the repo root (backend/app/seed.py -> ../../seed.json), else next to the backend
    package (the Docker image copies seed.json to /app/seed.json beside /app/app)."""
    env = os.environ.get("SEED_PATH")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    for candidate in (here.parents[2] / "seed.json", here.parents[1] / "seed.json"):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("seed.json not found: set SEED_PATH")


def load_seed_file(path: Path | None = None) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((path or seed_path()).read_text(encoding="utf-8"))
    return data


def _num(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"not a number: {value!r}")
    return Decimal(str(value))


def _ts(value: str | None) -> datetime | None:
    return None if value is None else clock.parse_ts(value)


def _req_ts(value: str) -> datetime:
    return clock.parse_ts(value)


def _date(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


def _req_date(value: str) -> date:
    return date.fromisoformat(value)


def _meeting_at(seed: dict[str, Any], team_id: str, ts: datetime | None) -> str | None:
    """INT-1: the seeded meeting of `team_id` whose [started_at, ended_at] (closed) contains `ts`. seed.json
    has no meeting links, only timestamps; the seed stores them as links, so every meeting (seeded or run
    in the app) means the same thing by "during the meeting": the records linked to it."""
    if ts is None:
        return None
    for mt in seed["meetings"]:
        ended = _ts(mt["ended_at"])
        if mt["team_id"] == team_id and ended is not None and _req_ts(mt["started_at"]) <= ts <= ended:
            return str(mt["id"])
    return None


def seed_rows(seed: dict[str, Any]) -> Rows:
    """Map seed.json onto table rows, parents first."""
    rows: Rows = {name: [] for name in TABLE_LOAD_ORDER}
    co = seed["company"]
    if co["timezone"] != COMPANY_TZ.key:  # INT-19: the rules run in one constant zone
        raise ValueError(f"seed company timezone {co['timezone']!r} is not {COMPANY_TZ.key!r}")
    rows["companies"].append({"id": co["id"], "name": co["name"], "timezone": co["timezone"]})
    for t in seed["teams"]:
        rows["teams"].append({"id": t["id"], "company_id": co["id"], "name": t["name"]})
    for u in seed["users"]:
        rows["users"].append({"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"]})
    for m in seed["memberships"]:
        rows["memberships"].append({"user_id": m["user_id"], "team_id": m["team_id"]})
    for m in seed["measurables"]:
        goal = m["goal"]
        rows["measurables"].append(
            {
                "id": m["id"],
                "team_id": m["team_id"],
                "name": m["name"],
                "owner_id": m["owner_id"],
                "unit": m["unit"],
                "goal_type": goal["type"],
                "goal_value": _num(goal.get("value")),
                "goal_min": _num(goal.get("min")),
                "goal_max": _num(goal.get("max")),
            }
        )
    for s in seed["scores"]:
        value = _num(s["value"])
        if value is None:
            raise ValueError(f"score without a value: {s}")
        rows["scores"].append(
            {"measurable_id": s["measurable_id"], "week_start": _req_date(s["week_start"]), "value": value}
        )
    for r in seed["rocks"]:
        rows["rocks"].append(
            {
                "id": r["id"],
                "team_id": r["team_id"],
                "title": r["title"],
                "owner_id": r["owner_id"],
                "quarter": r["quarter"],
                "status": r["status"],
            }
        )
    for ms in seed["milestones"]:
        rows["milestones"].append(
            {
                "id": ms["id"],
                "rock_id": ms["rock_id"],
                "title": ms["title"],
                "due_date": _req_date(ms["due_date"]),
                "done": bool(ms["done"]),
            }
        )
    for mt in seed["meetings"]:
        started = _req_ts(mt["started_at"])
        ended = _ts(mt["ended_at"])
        conclude_at = started + _CONCLUDE_OFFSET
        if ended is not None:
            conclude_at = min(conclude_at, ended)
        rows["meetings"].append(
            {
                "id": mt["id"],
                "team_id": mt["team_id"],
                "facilitator_id": mt["facilitator_id"],
                "started_at": started,
                "ended_at": ended,
                "section": "conclude" if ended is not None else "scorecard",
                "section_started_at": conclude_at if ended is not None else started,
            }
        )
        for uid in mt["attendee_ids"]:
            rows["meeting_attendees"].append({"meeting_id": mt["id"], "user_id": uid, "joined_at": started})
        for rating in mt["ratings"]:
            rows["meeting_ratings"].append(
                {
                    "meeting_id": mt["id"],
                    "user_id": rating["user_id"],
                    "rating": int(rating["rating"]),
                    "updated_at": ended or conclude_at,
                }
            )
    for i in seed["issues"]:
        source = i.get("source")
        rows["issues"].append(
            {
                "id": i["id"],
                "team_id": i["team_id"],
                "title": i["title"],
                "owner_id": i["owner_id"],
                "priority": i["priority"],
                "created_at": _req_ts(i["created_at"]),
                "solved_at": _ts(i["solved_at"]),
                "resolution_note": i["resolution_note"],
                "source_measurable_id": source["measurable_id"] if source else None,
                "source_week_start": _req_date(source["week_start"]) if source else None,
                "solved_in_meeting_id": _meeting_at(seed, i["team_id"], _ts(i["solved_at"])),
            }
        )
    for t in seed["todos"]:
        rows["todos"].append(
            {
                "id": t["id"],
                "team_id": t["team_id"],
                "title": t["title"],
                "owner_id": t["owner_id"],
                "due_date": _req_date(t["due_date"]),
                "done_at": _ts(t["done_at"]),
                "created_at": _req_ts(t["created_at"]),
                "source_issue_id": t["source_issue_id"],
                "created_in_meeting_id": _meeting_at(seed, t["team_id"], _req_ts(t["created_at"])),
            }
        )
    return rows


def insert_missing(session: Session, seed: dict[str, Any]) -> int:
    """Insert every seed row whose key is not present yet. Existing rows are never modified. Returns the
    number of rows inserted."""
    inserted = 0
    for name, table_rows in seed_rows(seed).items():
        if not table_rows:
            continue
        table = Base.metadata.tables[name]
        stmt = insert(table).values(table_rows).on_conflict_do_nothing().returning(*table.primary_key.columns)
        inserted += len(session.execute(stmt).all())
    return inserted


def truncate_all(session: Session) -> None:
    """Empty every application table, sessions and the clock included."""
    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    session.execute(text(f"TRUNCATE {names}"))


def lock(session: Session) -> None:
    """Serialize seed runs and test resets (transaction-scoped advisory lock; re-entrant)."""
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext('l10-seed'))"))


def reset(session: Session, seed: dict[str, Any], now: datetime) -> None:
    """Truncate, reload the seed exactly and pin the clock to `now`. The caller commits.
    Used by `--reset` and by the test-only `POST /api/__test__/reset`."""
    lock(session)
    truncate_all(session)
    insert_missing(session, seed)
    clock.anchor(session, now)


def is_seeded(session: Session, seed: dict[str, Any]) -> bool:
    return session.execute(select(Company.id).where(Company.id == seed["company"]["id"])).first() is not None


def run(mode: str, settings: Settings, seed: dict[str, Any]) -> str:
    engine = make_engine(settings)
    try:
        factory = make_session_factory(engine)
        with factory() as session, session.begin():
            lock(session)  # e.g. two `up`s against one database
            if mode == "reset":
                reset(session, seed, settings.app_now)
                return f"reset: seed reloaded, clock anchored at {clock.format_ts(settings.app_now)}"
            if mode == "anchor-clock":
                loaded = "" if is_seeded(session, seed) else f"loaded {insert_missing(session, seed)} rows; "
                clock.anchor(session, settings.app_now)
                return f"anchor-clock: {loaded}clock anchored at {clock.format_ts(settings.app_now)}"
            loaded = (
                "database already seeded, data left untouched"
                if is_seeded(session, seed)
                else f"loaded {insert_missing(session, seed)} rows"
            )
            created = clock.ensure_anchored(session, settings.app_now)
            kept = "clock anchored at APP_NOW" if created else "existing clock anchor kept"
            return f"seed: {loaded}; {kept}"
    finally:
        engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.seed", description="Load seed.json (see module doc)."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--reset", action="store_true", help="truncate everything, reload, re-anchor the clock"
    )
    group.add_argument(
        "--anchor-clock",
        action="store_true",
        help="re-anchor the clock to APP_NOW (loads the seed only into an empty database)",
    )
    args = parser.parse_args(argv)
    mode = "reset" if args.reset else "anchor-clock" if args.anchor_clock else "seed"
    print(run(mode, Settings(), load_seed_file()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
