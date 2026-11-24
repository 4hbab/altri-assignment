"""Raw-SQL harness for the DB-* constraint tests (PLAT-6). docs/contracts.md section 3 has the schema.

- `db`: a psycopg 3 connection inside one transaction that is always rolled back.
- `world`: valid parent rows with unique ids (two teams, three users, a measurable per team, an issue,
  an ended meeting, a rock), inserted inside that transaction. The tests never depend on seed rows.
- `rows`: insert helpers that build a *valid* row and apply overrides, so each negative test differs from
  its passing control in exactly one field.
- `rejects(*errors)`: runs the body in a savepoint and expects one of the given psycopg errors.

The constants mirror backend/tests/conftest.py (same env vars, same defaults). They are recomputed here
because pytest loads several `conftest` modules and `from conftest import ...` is ambiguous.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
SEED_PATH = REPO_ROOT / "seed.json"
SEED_NOW = "2026-11-11T15:00:00Z"


def libpq_url(url: str) -> str:
    """contracts.md section 2: DATABASE_URL is a libpq URL. Accept a SQLAlchemy-style `postgresql+psycopg://`
    too, by dropping the `+driver` part, so psycopg.connect() and the app see the same database."""
    return re.sub(r"^(postgres(?:ql)?)\+[A-Za-z0-9_]+://", r"\1://", url)


DATABASE_URL = libpq_url(os.environ.get("DATABASE_URL", "postgresql://l10:l10@localhost:5433/l10_test"))


def database_name(url: str) -> str:
    return str(conninfo_to_dict(url).get("dbname") or "")


@pytest.fixture(scope="session", autouse=True)
def _refuse_non_test_database() -> None:
    """These tests insert rows, reseed (`--reset` truncates) and create scratch databases: never let them
    near a database whose name does not end in `_test`."""
    name = database_name(DATABASE_URL)
    if not name.endswith("_test"):
        pytest.exit(
            f"refusing to run the DB tests against database {name!r} (DATABASE_URL={DATABASE_URL!r}): "
            "its name must end in '_test'. Point DATABASE_URL at the test stack, e.g. "
            "postgresql://l10:l10@localhost:5433/l10_test",
            returncode=4,
        )


T0 = datetime(2026, 11, 11, 15, 0, 0, tzinfo=UTC)  # fixed instants; never the system clock
T1 = datetime(2026, 11, 11, 16, 0, 0, tzinfo=UTC)
MONDAY = date(2026, 11, 2)


@pytest.fixture
def db() -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(DATABASE_URL) as conn:
        try:
            # force_rollback: nothing a test does is ever committed; nested conn.transaction() = savepoint
            with conn.transaction(force_rollback=True):
                yield conn
        finally:
            conn.rollback()


@pytest.fixture
def rejects(db: psycopg.Connection[Any]) -> Callable[..., AbstractContextManager[Any]]:
    @contextmanager
    def _rejects(*errors: type[BaseException]) -> Iterator[Any]:
        assert errors, "name the expected psycopg error class(es)"
        with pytest.raises(errors) as info, db.transaction():
            yield info

    return _rejects


@pytest.fixture
def accepts(db: psycopg.Connection[Any]) -> Callable[[], AbstractContextManager[Any]]:
    """A savepoint for a success-path insert; an exception fails the test with the real DB error."""
    return db.transaction


@dataclass
class World:
    sfx: str
    company: str
    team_a: str
    team_b: str
    admin: str
    member: str  # team_member in team_a and team_b
    observer: str
    measurable_a: str
    measurable_b: str
    issue_a: str  # unsolved, unlinked, in team_a
    meeting_a: str  # ended meeting in team_a
    rock_a: str

    def new_id(self, prefix: str) -> str:
        return f"{prefix}_dbt_{self.sfx}_{uuid.uuid4().hex[:8]}"


class Rows:
    """Valid-row builders. Every keyword overrides one column."""

    def __init__(self, conn: psycopg.Connection[Any], world: World):
        self.conn = conn
        self.w = world

    def _insert(self, table: str, values: dict[str, Any]) -> None:
        cols = ", ".join(values)
        marks = ", ".join(["%s"] * len(values))
        self.conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(values.values()))

    def company(self, **over: Any) -> str:
        cid = over.pop("id", self.w.new_id("co"))
        self._insert("companies", {"id": cid, "name": "DB Test Co 2", "timezone": "America/Chicago", **over})
        return cid

    def team(self, **over: Any) -> str:
        tid = over.pop("id", self.w.new_id("team"))
        self._insert("teams", {"id": tid, "company_id": self.w.company, "name": "DB Team C", **over})
        return tid

    def clock(self, **over: Any) -> None:
        """app_clock holds one row (id = 1): callers delete the existing row first."""
        self._insert("app_clock", {"id": 1, "base_instant": T0, "wall_anchor": T0, **over})

    def session(self, **over: Any) -> str:
        # 32 hex characters = 128 bits: valid whether the id column is text, bytea or uuid.
        sid = over.pop("id", uuid.uuid4().hex)
        self._insert(
            "sessions", {"id": sid, "user_id": self.w.member, "created_at": T0, "revoked_at": None, **over}
        )
        return sid

    def user(self, **over: Any) -> str:
        uid = over.pop("id", self.w.new_id("u"))
        self._insert(
            "users", {"id": uid, "name": "DB Test", "email": f"{uid}@dbt.test", "role": "team_member", **over}
        )
        return uid

    def membership(self, **over: Any) -> None:
        self._insert("memberships", {"user_id": self.w.member, "team_id": self.w.team_a, **over})

    def measurable(self, **over: Any) -> str:
        mid = over.pop("id", self.w.new_id("m"))
        self._insert(
            "measurables",
            {
                "id": mid,
                "team_id": self.w.team_a,
                "name": "DB test measurable",
                "owner_id": self.w.member,
                "unit": "count",
                "goal_type": "at_least",
                "goal_value": Decimal(10),
                "goal_min": None,
                "goal_max": None,
                **over,
            },
        )
        return mid

    def score(self, **over: Any) -> None:
        self._insert(
            "scores",
            {"measurable_id": self.w.measurable_a, "week_start": MONDAY, "value": Decimal("7.5"), **over},
        )

    def issue(self, **over: Any) -> str:
        iid = over.pop("id", self.w.new_id("i"))
        self._insert(
            "issues",
            {
                "id": iid,
                "team_id": self.w.team_a,
                "title": "DB test issue",
                "owner_id": self.w.member,
                "priority": None,
                "created_at": T0,
                "solved_at": None,
                "resolution_note": None,
                "source_measurable_id": None,
                "source_week_start": None,
                "solved_in_meeting_id": None,
                **over,
            },
        )
        return iid

    def linked_issue(self, **over: Any) -> str:
        return self.issue(
            **{"source_measurable_id": self.w.measurable_a, "source_week_start": MONDAY, **over}
        )

    def solve(self, issue_id: str, note: str | None = "Fixed it.") -> None:
        self.conn.execute(
            "UPDATE issues SET solved_at = %s, resolution_note = %s WHERE id = %s", [T1, note, issue_id]
        )

    def todo(self, **over: Any) -> str:
        tid = over.pop("id", self.w.new_id("t"))
        self._insert(
            "todos",
            {
                "id": tid,
                "team_id": self.w.team_a,
                "title": "DB test to-do",
                "owner_id": self.w.member,
                "due_date": date(2026, 11, 18),
                "done_at": None,
                "created_at": T0,
                "source_issue_id": None,
                "created_in_meeting_id": None,
                **over,
            },
        )
        return tid

    def meeting(self, **over: Any) -> str:
        mid = over.pop("id", self.w.new_id("mt"))
        self._insert(
            "meetings",
            {
                "id": mid,
                "team_id": self.w.team_a,
                "facilitator_id": self.w.member,
                "started_at": T0,
                "ended_at": None,
                "section": "scorecard",
                "section_started_at": T0,
                **over,
            },
        )
        return mid

    def attendee(self, **over: Any) -> None:
        self._insert(
            "meeting_attendees",
            {"meeting_id": self.w.meeting_a, "user_id": self.w.member, "joined_at": T0, **over},
        )

    def rating(self, **over: Any) -> None:
        """A rating by an attendee: the rater is made an attendee first unless `attend=False` (DB-22)."""
        attend = over.pop("attend", True)
        values = {
            "meeting_id": self.w.meeting_a,
            "user_id": self.w.member,
            "rating": 8,
            "updated_at": T0,
            **over,
        }
        if attend:
            self.conn.execute(
                "INSERT INTO meeting_attendees (meeting_id, user_id, joined_at) VALUES (%s, %s, %s)"
                " ON CONFLICT DO NOTHING",
                [values["meeting_id"], values["user_id"], T0],
            )
        self._insert("meeting_ratings", values)

    def rock(self, **over: Any) -> str:
        rid = over.pop("id", self.w.new_id("r"))
        self._insert(
            "rocks",
            {
                "id": rid,
                "team_id": self.w.team_a,
                "title": "DB test rock",
                "owner_id": self.w.member,
                "quarter": "2026-Q4",
                "status": "on_track",
                **over,
            },
        )
        return rid

    def milestone(self, **over: Any) -> str:
        msid = over.pop("id", self.w.new_id("ms"))
        self._insert(
            "milestones",
            {
                "id": msid,
                "rock_id": self.w.rock_a,
                "title": "DB test milestone",
                "due_date": date(2026, 12, 1),
                "done": False,
                **over,
            },
        )
        return msid


@pytest.fixture
def world(db: psycopg.Connection[Any]) -> World:
    sfx = uuid.uuid4().hex[:10]

    def i(prefix: str) -> str:
        return f"{prefix}_dbt_{sfx}"

    w = World(
        sfx=sfx,
        company=i("co"),
        team_a=i("team_a"),
        team_b=i("team_b"),
        admin=i("u_admin"),
        member=i("u_member"),
        observer=i("u_obs"),
        measurable_a=i("m_a"),
        measurable_b=i("m_b"),
        issue_a=i("i_a"),
        meeting_a=i("mt_a"),
        rock_a=i("r_a"),
    )
    with db.transaction():
        db.execute(
            "INSERT INTO companies (id, name, timezone) VALUES (%s, %s, %s)",
            [w.company, "DB Test Co", "America/Chicago"],
        )
        for team, name in ((w.team_a, "DB Team A"), (w.team_b, "DB Team B")):
            db.execute(
                "INSERT INTO teams (id, company_id, name) VALUES (%s, %s, %s)", [team, w.company, name]
            )
        r = Rows(db, w)
        r.user(id=w.admin, role="admin")
        r.user(id=w.member, role="team_member")
        r.user(id=w.observer, role="observer")
        r.membership(user_id=w.member, team_id=w.team_a)
        r.membership(user_id=w.member, team_id=w.team_b)
        r.membership(user_id=w.observer, team_id=w.team_a)
        r.measurable(id=w.measurable_a, team_id=w.team_a)
        r.measurable(id=w.measurable_b, team_id=w.team_b)
        r.issue(id=w.issue_a)
        r.meeting(id=w.meeting_a, ended_at=T1, section="conclude")
        r.rock(id=w.rock_a)
    return w


@pytest.fixture
def rows(db: psycopg.Connection[Any], world: World) -> Rows:
    return Rows(db, world)


@pytest.fixture
def autocommit_conn() -> Iterator[psycopg.Connection[Any]]:
    """For tests that must observe what a subprocess committed (DB-09). Holds no locks between statements."""
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        yield conn


@pytest.fixture(scope="session")
def database_url() -> str:
    return DATABASE_URL


@pytest.fixture(scope="session")
def seed_data() -> dict[str, Any]:
    return dict(json.loads(SEED_PATH.read_text()))


@pytest.fixture
def run_seed() -> Callable[..., subprocess.CompletedProcess[str]]:
    """Run `python -m app.seed [args]` like a deploy: same interpreter, cwd=backend, env DATABASE_URL."""

    def _run(*args: str, app_now: str = SEED_NOW) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "DATABASE_URL": DATABASE_URL, "APP_NOW": app_now}
        proc = subprocess.run(
            [sys.executable, "-m", "app.seed", *args],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert proc.returncode == 0, (
            f"python -m app.seed {' '.join(args)} exited {proc.returncode}\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
        return proc

    return _run


@pytest.fixture
def run_backend() -> Callable[..., subprocess.CompletedProcess[str]]:
    """Run `python -m <args>` in backend/ against an explicit database (DB-21). Does not assert."""

    def _run(*args: str, database_url: str, timeout: int = 180) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "DATABASE_URL": database_url, "APP_NOW": SEED_NOW}
        return subprocess.run(
            [sys.executable, "-m", *args],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    return _run
