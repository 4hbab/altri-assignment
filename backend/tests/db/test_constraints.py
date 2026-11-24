"""Database constraints reject invalid data on their own (PLAT-6). DB-01..DB-11 plus DB-12..DB-19.

Every statement goes straight to Postgres through psycopg 3, bypassing the app. Each test runs inside a
transaction that is rolled back (see conftest.py). Each negative case is paired with a passing control that
differs only in the offending field, so a test cannot pass because some unrelated constraint fired.
Schema contract: docs/contracts.md section 3 (table and column names fixed; constraint names free).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import (
    CheckViolation,
    ForeignKeyViolation,
    InvalidTextRepresentation,
    NotNullViolation,
    UniqueViolation,
)
from sqlalchemy import text as sql_text

pytestmark = pytest.mark.db

# Same values as this folder's conftest.py (not imported: several `conftest` modules share that name).
SEED_NOW = "2026-11-11T15:00:00Z"
T0 = datetime(2026, 11, 11, 15, 0, 0, tzinfo=UTC)
T1 = datetime(2026, 11, 11, 16, 0, 0, tzinfo=UTC)
MONDAY = date(2026, 11, 2)

ENUM_REJECTED = (CheckViolation, InvalidTextRepresentation)  # CHECK constraint or a Postgres enum type
MISSING = "does_not_exist_dbt"


def utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def unsolved_count(db: Any, measurable_id: str, week: date) -> int:
    row = db.execute(
        "SELECT count(*) FROM issues"
        " WHERE source_measurable_id = %s AND source_week_start = %s AND solved_at IS NULL",
        [measurable_id, week],
    ).fetchone()
    return int(row[0])


# ================================================================ DB-01 / DB-02: one unsolved Issue per cell


def test_DB_01_second_unsolved_issue_for_same_measurable_week_is_rejected(rows, rejects, accepts) -> None:
    with accepts():
        rows.linked_issue()
    with rejects(UniqueViolation):
        rows.linked_issue()


def test_DB_01b_other_week_other_measurable_and_unlinked_issues_are_allowed(db, rows, world, accepts) -> None:
    with accepts():
        rows.linked_issue()
        rows.linked_issue(source_week_start=date(2026, 10, 26))  # same measurable, other week
        rows.linked_issue(team_id=world.team_b, source_measurable_id=world.measurable_b)  # other measurable
        rows.issue()  # unlinked (NULL source) x3
        rows.issue()
        rows.issue()
    assert unsolved_count(db, world.measurable_a, MONDAY) == 1


def test_DB_01c_on_conflict_uses_the_partial_unique_index_as_arbiter(db, rows, world) -> None:
    # The app's Make it an Issue is INSERT ... ON CONFLICT on this index (RULE-8). The index must be
    # inferable from exactly this conflict target and predicate, or Postgres raises instead of DO NOTHING.
    sql = """
        INSERT INTO issues (id, team_id, title, owner_id, priority, created_at, solved_at, resolution_note,
                            source_measurable_id, source_week_start, solved_in_meeting_id)
        VALUES (%s, %s, 'DB test issue', %s, NULL, %s, NULL, NULL, %s, %s, NULL)
        ON CONFLICT (source_measurable_id, source_week_start) WHERE solved_at IS NULL DO NOTHING
        RETURNING id
    """
    first, second = world.new_id("i"), world.new_id("i")
    args = [world.team_a, world.member, T0, world.measurable_a, MONDAY]
    assert db.execute(sql, [first, *args]).fetchone() == (first,)
    assert db.execute(sql, [second, *args]).fetchone() is None
    assert unsolved_count(db, world.measurable_a, MONDAY) == 1


def test_DB_01d_reopening_a_solved_issue_while_another_is_unsolved_is_rejected(
    db, rows, rejects, accepts
) -> None:
    with accepts():
        old = rows.linked_issue()
        rows.solve(old)
        rows.linked_issue()
    with rejects(UniqueViolation):
        db.execute("UPDATE issues SET solved_at = NULL, resolution_note = NULL WHERE id = %s", [old])


def test_DB_02_new_unsolved_issue_after_the_linked_one_is_solved_is_allowed(db, rows, world, accepts) -> None:
    with accepts():
        first = rows.linked_issue()
        rows.solve(first)
        second = rows.linked_issue()  # i6 pattern: solved link does not block a new one
        rows.solve(second)
        rows.linked_issue()  # and again: several solved ones can coexist
    total = db.execute(
        "SELECT count(*) FROM issues WHERE source_measurable_id = %s AND source_week_start = %s",
        [world.measurable_a, MONDAY],
    ).fetchone()[0]
    assert total == 3
    assert unsolved_count(db, world.measurable_a, MONDAY) == 1


# ================================================================ DB-03: one active meeting per team


def test_DB_03_second_active_meeting_for_the_same_team_is_rejected(rows, rejects, accepts) -> None:
    with accepts():
        rows.meeting()
    with rejects(UniqueViolation):
        rows.meeting()


def test_DB_03b_ended_meetings_and_other_teams_do_not_block(db, rows, world, rejects, accepts) -> None:
    with accepts():
        rows.meeting(ended_at=T1)  # a second ended meeting (world has one already)
        active = rows.meeting()
        rows.meeting(team_id=world.team_b)  # active in another team
    with accepts():
        db.execute("UPDATE meetings SET ended_at = %s WHERE id = %s", [T1, active])
        rows.meeting()  # once ended, a new one may start
    with rejects(UniqueViolation):
        db.execute("UPDATE meetings SET ended_at = NULL WHERE id = %s", [active])  # re-activating the old one


# ================================================================ DB-04: priority 1..5, rating 1..10


@pytest.mark.parametrize("priority", [0, 6, -1, 100])
def test_DB_04_issue_priority_outside_1_to_5_is_rejected(rows, rejects, priority: int) -> None:
    with rejects(CheckViolation):
        rows.issue(priority=priority)


@pytest.mark.parametrize("priority", [1, 2, 3, 4, 5, None])
def test_DB_04b_issue_priority_1_to_5_or_null_is_allowed(rows, accepts, priority: int | None) -> None:
    with accepts():
        rows.issue(priority=priority)


def test_DB_04c_priority_update_out_of_range_is_rejected(db, world, rejects) -> None:
    with rejects(CheckViolation):
        db.execute("UPDATE issues SET priority = 6 WHERE id = %s", [world.issue_a])


@pytest.mark.parametrize("rating", [0, 11, -1])
def test_DB_04d_rating_outside_1_to_10_is_rejected(rows, rejects, rating: int) -> None:
    with rejects(CheckViolation):
        rows.rating(rating=rating)


@pytest.mark.parametrize("rating", [1, 10])
def test_DB_04e_rating_boundaries_are_allowed(rows, accepts, rating: int) -> None:
    with accepts():
        rows.rating(rating=rating)


def test_DB_04f_rating_update_out_of_range_is_rejected(db, rows, world, accepts, rejects) -> None:
    with accepts():
        rows.rating()
    with rejects(CheckViolation):
        db.execute(
            "UPDATE meeting_ratings SET rating = 11 WHERE meeting_id = %s AND user_id = %s",
            [world.meeting_a, world.member],
        )


# ================================================================ DB-05: scores


@pytest.mark.parametrize(
    "week_start",
    [date(2026, 11, 3), date(2026, 11, 8), date(2026, 11, 1), date(2026, 11, 7)],
    ids=["tuesday", "sunday", "dst-sunday", "saturday"],
)
def test_DB_05_score_week_start_must_be_a_monday(rows, rejects, accepts, week_start: date) -> None:
    with accepts():
        rows.score(week_start=MONDAY)
    with rejects(CheckViolation):
        rows.score(week_start=week_start)


def test_DB_05_duplicate_score_for_measurable_week_is_rejected(rows, rejects, accepts) -> None:
    with accepts():
        rows.score()
        rows.score(week_start=date(2026, 10, 26))
    with rejects(UniqueViolation):
        rows.score(value=Decimal(3))


def test_DB_05b_score_value_is_required(rows, rejects) -> None:
    with rejects(NotNullViolation):
        rows.score(value=None)


def test_DB_05c_score_values_round_trip_without_float_noise(db, rows, world, accepts) -> None:
    with accepts():
        rows.score(value=Decimal("3.0"))
        rows.score(week_start=date(2026, 10, 26), value=Decimal("4.5"))
        rows.score(week_start=date(2026, 10, 19), value=Decimal("-2.25"))
    got = dict(
        db.execute("SELECT week_start, value FROM scores WHERE measurable_id = %s", [world.measurable_a])
    )
    assert got == {
        MONDAY: Decimal("3.0"),
        date(2026, 10, 26): Decimal("4.5"),
        date(2026, 10, 19): Decimal("-2.25"),
    }
    assert all(isinstance(v, Decimal) for v in got.values()), "scores must be numeric, not float"


# ================================================================ DB-06: solved <=> note


@pytest.mark.parametrize(
    ("solved_at", "note"),
    [
        (T1, None),  # solved without a note
        (None, "A note"),  # a note without being solved
        (T1, ""),  # solved with an empty note
        (T1, "   "),  # solved with a blank note
    ],
    ids=["solved-no-note", "note-not-solved", "empty-note", "blank-note"],
)
def test_DB_06_solved_at_and_note_must_be_set_together(rows, rejects, accepts, solved_at, note) -> None:
    with accepts():
        rows.issue(solved_at=T1, resolution_note="Fixed it.")
    with rejects(CheckViolation):
        rows.issue(solved_at=solved_at, resolution_note=note)


def test_DB_06b_solving_by_update_without_note_is_rejected(rows, world, rejects) -> None:
    with rejects(CheckViolation):
        rows.solve(world.issue_a, note=None)
    with rejects(CheckViolation):
        rows.solve(world.issue_a, note=" ")


# ================================================================ DB-07: foreign keys


@pytest.mark.parametrize(
    "override",
    [
        {"team_id": MISSING},
        {"owner_id": MISSING},
        {"source_issue_id": MISSING},
        {"created_in_meeting_id": MISSING},
    ],
    ids=["team", "owner", "source_issue", "created_in_meeting"],
)
def test_DB_07_todo_with_dangling_reference_is_rejected(
    rows, rejects, accepts, override: dict[str, Any]
) -> None:
    with accepts():
        rows.todo()
    with rejects(ForeignKeyViolation):
        rows.todo(**override)


@pytest.mark.parametrize(
    "override",
    [
        {"team_id": MISSING},
        {"owner_id": MISSING},
        {"source_measurable_id": MISSING, "source_week_start": MONDAY},
        {"solved_in_meeting_id": MISSING, "solved_at": T1, "resolution_note": "Fixed it."},
    ],
    ids=["team", "owner", "source_measurable", "solved_in_meeting"],
)
def test_DB_07_issue_with_dangling_reference_is_rejected(
    rows, rejects, accepts, override: dict[str, Any]
) -> None:
    with accepts():
        rows.issue()
    with rejects(ForeignKeyViolation):
        rows.issue(**override)


@pytest.mark.parametrize(
    ("kind", "override"),
    [
        ("score", {"measurable_id": MISSING}),
        ("measurable", {"team_id": MISSING}),
        ("measurable", {"owner_id": MISSING}),
        ("rock", {"team_id": MISSING}),
        ("rock", {"owner_id": MISSING}),
        ("milestone", {"rock_id": MISSING}),
        ("membership", {"user_id": MISSING}),
        ("membership", {"team_id": MISSING}),
        ("meeting", {"team_id": MISSING}),
        ("meeting", {"facilitator_id": MISSING}),
        ("attendee", {"meeting_id": MISSING}),
        ("attendee", {"user_id": MISSING}),
        ("rating", {"meeting_id": MISSING}),
        ("rating", {"user_id": MISSING}),
        ("session", {"user_id": MISSING}),
    ],
    ids=lambda v: v if isinstance(v, str) else next(iter(v)),
)
def test_DB_07b_other_dangling_references_are_rejected(
    db, rows, world, rejects, accepts, kind, override
) -> None:
    valid: dict[str, dict[str, Any]] = {
        "meeting": {"team_id": world.team_b},  # team_a's slot is free too, but keep the control independent
        "membership": {"user_id": world.admin},  # admin is not yet a member of team_a
    }
    insert = getattr(rows, kind)
    with accepts():
        insert(**valid.get(kind, {}))
    if kind == "meeting":
        db.execute("UPDATE meetings SET ended_at = %s WHERE team_id = %s", [T1, world.team_b])
    # A rating's dangling reference must fail on meeting_ratings itself, not on the helper's attendee row.
    extra = {"attend": False} if kind == "rating" else {}
    with rejects(ForeignKeyViolation):
        insert(**{**valid.get(kind, {}), **override, **extra})


def test_DB_07c_team_with_dangling_company_is_rejected(db, rejects) -> None:
    with rejects(ForeignKeyViolation):
        db.execute("INSERT INTO teams (id, company_id, name) VALUES ('team_dbt_x', %s, 'X')", [MISSING])


# ================================================================ DB-08: enums


@pytest.mark.parametrize(
    ("table", "column", "bad", "good"),
    [
        ("users", "role", "superuser", "observer"),
        ("users", "role", "Admin", "admin"),
        ("users", "role", "", "team_member"),
        ("measurables", "goal_type", "greater_than", "at_least"),
        ("rocks", "status", "blocked", "complete"),
        ("rocks", "status", "on-track", "off_track"),
        ("meetings", "section", "headlines", "ids"),
    ],
    ids=[
        "role-superuser",
        "role-case",
        "role-empty",
        "goal-type",
        "rock-status",
        "rock-status-dash",
        "section",
    ],
)
def test_DB_08_unknown_enum_value_is_rejected(
    db, rows, world, rejects, accepts, table, column, bad, good
) -> None:
    # The value is a SQL literal (not a parameter) so a Postgres enum type reports 22P02, not a type mismatch.
    def insert(value: str) -> None:
        nid = world.new_id("x")
        if table == "users":
            db.execute(
                f"INSERT INTO users (id, name, email, role) VALUES (%s, 'X', %s, '{value}')",
                [nid, f"{nid}@dbt.test"],
            )
        elif table == "measurables":
            db.execute(
                "INSERT INTO measurables"
                " (id, team_id, name, owner_id, unit, goal_type, goal_value, goal_min, goal_max)"
                f" VALUES (%s, %s, 'X', %s, 'count', '{value}', 10, NULL, NULL)",
                [nid, world.team_a, world.member],
            )
        elif table == "rocks":
            db.execute(
                "INSERT INTO rocks (id, team_id, title, owner_id, quarter, status)"
                f" VALUES (%s, %s, 'X', %s, '2026-Q4', '{value}')",
                [nid, world.team_a, world.member],
            )
        else:
            db.execute(
                "INSERT INTO meetings"
                " (id, team_id, facilitator_id, started_at, ended_at, section, section_started_at)"
                f" VALUES (%s, %s, %s, %s, %s, '{value}', %s)",
                [nid, world.team_b, world.member, T0, T1, T0],
            )

    with accepts():
        insert(good)
    with rejects(*ENUM_REJECTED):
        insert(bad)


@pytest.mark.parametrize("value", ["admin", "team_member", "observer"])
def test_DB_08b_every_contract_role_is_accepted(rows, accepts, value: str) -> None:
    with accepts():
        rows.user(role=value)


@pytest.mark.parametrize("value", ["on_track", "off_track", "complete"])
def test_DB_08c_every_contract_rock_status_is_accepted(rows, accepts, value: str) -> None:
    with accepts():
        rows.rock(status=value)


@pytest.mark.parametrize("value", ["scorecard", "ids", "conclude"])
def test_DB_08d_every_contract_section_is_accepted(rows, world, accepts, value: str) -> None:
    with accepts():
        rows.meeting(section=value, ended_at=T1)


# ================================================================ DB-09: idempotent seed (PLAT-2)

KEYS_SQL = {
    "companies": "SELECT id FROM companies",
    "teams": "SELECT id FROM teams",
    "users": "SELECT id FROM users",
    "memberships": "SELECT user_id, team_id FROM memberships",
    "measurables": "SELECT id FROM measurables",
    "scores": "SELECT measurable_id, week_start::text FROM scores",
    "rocks": "SELECT id FROM rocks",
    "milestones": "SELECT id FROM milestones",
    "issues": "SELECT id FROM issues",
    "todos": "SELECT id FROM todos",
    "meetings": "SELECT id FROM meetings",
    "meeting_attendees": "SELECT meeting_id, user_id FROM meeting_attendees",
    "meeting_ratings": "SELECT meeting_id, user_id FROM meeting_ratings",
    "app_clock": "SELECT id FROM app_clock",
}


def snapshot(conn: Any) -> dict[str, list[tuple[Any, ...]]]:
    return {table: sorted(tuple(r) for r in conn.execute(sql).fetchall()) for table, sql in KEYS_SQL.items()}


def expected_keys(seed: dict[str, Any]) -> dict[str, list[tuple[Any, ...]]]:
    ids = lambda key: sorted((r["id"],) for r in seed[key])  # noqa: E731
    return {
        "companies": [(seed["company"]["id"],)],
        "teams": ids("teams"),
        "users": ids("users"),
        "memberships": sorted((m["user_id"], m["team_id"]) for m in seed["memberships"]),
        "measurables": ids("measurables"),
        "scores": sorted((s["measurable_id"], s["week_start"]) for s in seed["scores"]),
        "rocks": ids("rocks"),
        "milestones": ids("milestones"),
        "issues": ids("issues"),
        "todos": ids("todos"),
        "meetings": ids("meetings"),
        "meeting_attendees": sorted((mt["id"], u) for mt in seed["meetings"] for u in mt["attendee_ids"]),
        "meeting_ratings": sorted((mt["id"], r["user_id"]) for mt in seed["meetings"] for r in mt["ratings"]),
        "app_clock": [(1,)],
    }


def test_DB_09_seed_script_run_twice_keeps_counts_and_ids(run_seed, autocommit_conn, seed_data) -> None:
    run_seed("--reset")  # known baseline: exactly the seed
    run_seed()
    first = snapshot(autocommit_conn)
    run_seed()  # rerun must not fail, duplicate or renumber anything
    second = snapshot(autocommit_conn)
    expected = expected_keys(seed_data)
    assert first == second, "second seed run changed the data"
    for table in KEYS_SQL:
        assert len(second[table]) == len(expected[table]), f"{table}: row count"
        assert second[table] == expected[table], f"{table}: ids differ from seed.json"


def _num(v: Any) -> Decimal | None:
    return None if v is None else Decimal(str(v))


def _ts(v: str | None) -> datetime | None:
    return None if v is None else utc(v)


def test_DB_09b_seed_values_round_trip(run_seed, autocommit_conn, seed_data) -> None:
    run_seed("--reset")
    q = autocommit_conn.execute
    s = seed_data

    assert q("SELECT id, name, timezone FROM companies").fetchall() == [
        (s["company"]["id"], s["company"]["name"], s["company"]["timezone"])
    ]
    assert sorted(q("SELECT id, company_id, name FROM teams").fetchall()) == sorted(
        (t["id"], s["company"]["id"], t["name"]) for t in s["teams"]
    )
    assert sorted(q("SELECT id, name, email, role::text FROM users").fetchall()) == sorted(
        (u["id"], u["name"], u["email"], u["role"]) for u in s["users"]
    )

    got = sorted(
        q(
            "SELECT id, team_id, name, owner_id, unit, goal_type::text, goal_value, goal_min, goal_max"
            " FROM measurables"
        ).fetchall()
    )
    want = sorted(
        (
            m["id"],
            m["team_id"],
            m["name"],
            m["owner_id"],
            m["unit"],
            m["goal"]["type"],
            _num(m["goal"].get("value")),
            _num(m["goal"].get("min")),
            _num(m["goal"].get("max")),
        )
        for m in s["measurables"]
    )
    assert got == want

    got_scores = {(m, w): v for m, w, v in q("SELECT measurable_id, week_start, value FROM scores")}
    assert got_scores == {
        (x["measurable_id"], date.fromisoformat(x["week_start"])): _num(x["value"]) for x in s["scores"]
    }
    assert all(isinstance(v, Decimal) for v in got_scores.values())

    assert sorted(
        q("SELECT id, team_id, title, owner_id, quarter, status::text FROM rocks").fetchall()
    ) == sorted(
        (r["id"], r["team_id"], r["title"], r["owner_id"], r["quarter"], r["status"]) for r in s["rocks"]
    )
    assert sorted(q("SELECT id, rock_id, title, due_date, done FROM milestones").fetchall()) == sorted(
        (m["id"], m["rock_id"], m["title"], date.fromisoformat(m["due_date"]), m["done"])
        for m in s["milestones"]
    )

    got_issues = sorted(
        q(
            "SELECT id, team_id, title, owner_id, priority, created_at, solved_at, resolution_note,"
            " source_measurable_id, source_week_start FROM issues"
        ).fetchall()
    )
    want_issues = sorted(
        (
            i["id"],
            i["team_id"],
            i["title"],
            i["owner_id"],
            i["priority"],
            _ts(i["created_at"]),
            _ts(i["solved_at"]),
            i["resolution_note"],
            (i["source"] or {}).get("measurable_id"),
            date.fromisoformat(i["source"]["week_start"]) if i["source"] else None,
        )
        for i in s["issues"]
    )
    assert got_issues == want_issues

    got_todos = sorted(
        q(
            "SELECT id, team_id, title, owner_id, due_date, done_at, created_at, source_issue_id FROM todos"
        ).fetchall()
    )
    want_todos = sorted(
        (
            t["id"],
            t["team_id"],
            t["title"],
            t["owner_id"],
            date.fromisoformat(t["due_date"]),
            _ts(t["done_at"]),
            _ts(t["created_at"]),
            t["source_issue_id"],
        )
        for t in s["todos"]
    )
    assert got_todos == want_todos

    assert sorted(
        q("SELECT id, team_id, facilitator_id, started_at, ended_at FROM meetings").fetchall()
    ) == sorted(
        (m["id"], m["team_id"], m["facilitator_id"], _ts(m["started_at"]), _ts(m["ended_at"]))
        for m in s["meetings"]
    )
    assert sorted(q("SELECT meeting_id, user_id, rating FROM meeting_ratings").fetchall()) == sorted(
        (m["id"], r["user_id"], r["rating"]) for m in s["meetings"] for r in m["ratings"]
    )


def _clock_base(conn: Any) -> datetime:
    rows = conn.execute("SELECT base_instant FROM app_clock").fetchall()
    assert len(rows) == 1, f"app_clock must hold exactly one row, has {len(rows)}"
    return rows[0][0]


def test_DB_09c_reset_pins_the_clock_anchor_to_app_now(run_seed, autocommit_conn) -> None:
    try:
        run_seed("--reset", app_now="2026-11-16T06:00:00Z")
        assert _clock_base(autocommit_conn) == utc("2026-11-16T06:00:00Z")
    finally:
        run_seed("--reset")
    assert _clock_base(autocommit_conn) == utc(SEED_NOW)


def test_DB_09d_plain_seed_rerun_keeps_the_clock_anchor(run_seed, autocommit_conn) -> None:
    # INT-4: the anchor "survives restarts". A deploy reruns the plain seed on every start, so only
    # --reset may move it (contracts.md section 2, app/seed.py).
    try:
        run_seed("--reset", app_now="2026-11-16T06:00:00Z")
        run_seed(app_now=SEED_NOW)
        assert _clock_base(autocommit_conn) == utc("2026-11-16T06:00:00Z")
    finally:
        run_seed("--reset")


DATA_TABLES = [t for t in KEYS_SQL if t != "app_clock"]


def full_rows(conn: Any) -> dict[str, list[str]]:
    """Every column of every data row (not just keys), order-independent."""
    return {
        t: sorted(repr(tuple(r)) for r in conn.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier(t))))
        for t in DATA_TABLES
    }


def test_DB_09e_anchor_clock_re_anchors_without_touching_data(run_seed, autocommit_conn) -> None:
    # contracts.md section 2: `--anchor-clock` (what the compose `seed` service runs on every `up`) moves
    # the clock to APP_NOW and leaves data alone. Dirty rows first, so a hidden reload would show.
    try:
        run_seed("--reset")
        autocommit_conn.execute("UPDATE todos SET done_at = NULL WHERE id = 't28'")
        autocommit_conn.execute("UPDATE issues SET priority = 1 WHERE id = 'i2'")
        autocommit_conn.execute("DELETE FROM scores WHERE measurable_id = 'm5' AND week_start = '2026-11-09'")
        before = full_rows(autocommit_conn)

        run_seed("--anchor-clock", app_now="2026-11-20T12:34:56Z")

        assert _clock_base(autocommit_conn) == utc("2026-11-20T12:34:56Z")
        assert full_rows(autocommit_conn) == before, "--anchor-clock must not change any data row"
        # and a plain seed afterwards keeps the new anchor (DB-09d) while --anchor-clock can move it again
        run_seed("--anchor-clock", app_now=SEED_NOW)
        assert _clock_base(autocommit_conn) == utc(SEED_NOW)
        assert full_rows(autocommit_conn) == before
    finally:
        run_seed("--reset")


def test_DB_09g_seed_refuses_a_company_in_another_time_zone(seed_data) -> None:
    # INT-19: the rules run in America/Chicago only; loading a company in another zone would make every
    # week, day and quarter silently wrong, so the seed refuses it. Control: the real seed maps cleanly.
    from app.seed import seed_rows

    assert seed_rows(seed_data)["companies"][0]["timezone"] == "America/Chicago"
    other = {**seed_data, "company": {**seed_data["company"], "timezone": "Europe/London"}}
    with pytest.raises(ValueError, match="Europe/London"):
        seed_rows(other)


def test_DB_09f_plain_seed_rerun_never_resurrects_deleted_rows(run_seed, autocommit_conn) -> None:
    # INT-15: a plain `python -m app.seed` on a seeded database leaves the data alone, so a row a user
    # deleted (here: a cleared score) stays deleted instead of coming back from seed.json.
    gone = "SELECT count(*) FROM scores WHERE measurable_id = 'm5' AND week_start = '2026-11-09'"
    try:
        run_seed("--reset")
        assert autocommit_conn.execute(gone).fetchone()[0] == 1, "seed.json has a score for m5, Nov 9"
        autocommit_conn.execute("DELETE FROM scores WHERE measurable_id = 'm5' AND week_start = '2026-11-09'")
        before = full_rows(autocommit_conn)

        run_seed()

        assert autocommit_conn.execute(gone).fetchone()[0] == 0, "the plain seed resurrected a deleted score"
        assert full_rows(autocommit_conn) == before
    finally:
        run_seed("--reset")
    assert autocommit_conn.execute(gone).fetchone()[0] == 1, "--reset restores the seed"


# ================================================================ DB-10: cross-team composite FKs


def test_DB_10_todo_source_issue_must_be_in_the_same_team(rows, world, rejects, accepts) -> None:
    with accepts():
        rows.todo(team_id=world.team_a, source_issue_id=world.issue_a)
    with rejects(ForeignKeyViolation):
        rows.todo(team_id=world.team_b, source_issue_id=world.issue_a)


def test_DB_10_issue_source_measurable_must_be_in_the_same_team(rows, world, rejects, accepts) -> None:
    # Different weeks, so the one-unsolved-per-(measurable, week) index cannot fire before the FK does.
    with accepts():
        rows.linked_issue(
            team_id=world.team_a,
            source_measurable_id=world.measurable_a,
            source_week_start=date(2026, 10, 26),
        )
    with rejects(ForeignKeyViolation):
        rows.linked_issue(team_id=world.team_b, source_measurable_id=world.measurable_a)


def test_DB_10b_moving_a_linked_row_to_another_team_is_rejected(db, rows, world, rejects, accepts) -> None:
    with accepts():
        todo = rows.todo(source_issue_id=world.issue_a)
        issue = rows.linked_issue()
    with rejects(ForeignKeyViolation):
        db.execute("UPDATE todos SET team_id = %s WHERE id = %s", [world.team_b, todo])
    with rejects(ForeignKeyViolation):
        db.execute("UPDATE issues SET team_id = %s WHERE id = %s", [world.team_b, issue])


def test_DB_10d_meeting_links_must_be_in_the_same_team(rows, world, rejects, accepts) -> None:
    # An Issue solved in, or a To-Do created in, a meeting of ANOTHER team is rejected by the composite
    # FKs (team_id, solved_in_meeting_id / created_in_meeting_id) -> meetings(team_id, id).
    solved = {"solved_at": T1, "resolution_note": "Fixed it."}
    with accepts():
        rows.issue(team_id=world.team_a, solved_in_meeting_id=world.meeting_a, **solved)
        rows.todo(team_id=world.team_a, created_in_meeting_id=world.meeting_a)
    with rejects(ForeignKeyViolation):
        rows.issue(team_id=world.team_b, solved_in_meeting_id=world.meeting_a, **solved)
    with rejects(ForeignKeyViolation):
        rows.todo(team_id=world.team_b, created_in_meeting_id=world.meeting_a)


def test_DB_10d_moving_a_meeting_linked_row_to_another_team_is_rejected(
    db, rows, world, rejects, accepts
) -> None:
    with accepts():
        issue = rows.issue(solved_in_meeting_id=world.meeting_a, solved_at=T1, resolution_note="Fixed it.")
        todo = rows.todo(created_in_meeting_id=world.meeting_a)
    with rejects(ForeignKeyViolation):
        db.execute("UPDATE issues SET team_id = %s WHERE id = %s", [world.team_b, issue])
    with rejects(ForeignKeyViolation):
        db.execute("UPDATE todos SET team_id = %s WHERE id = %s", [world.team_b, todo])


def test_DB_10c_seed_rows_from_the_plan(db, rejects, accepts) -> None:
    # The literal plan rows: To-Do in team_sales sourced from i1 (team_lead);
    # Issue in team_ops sourced from m1 (team_lead).
    present = db.execute(
        "SELECT (SELECT count(*) FROM teams WHERE id IN ('team_lead', 'team_sales', 'team_ops')),"
        "       (SELECT team_id FROM issues WHERE id = 'i1'),"
        "       (SELECT team_id FROM measurables WHERE id = 'm1'),"
        "       (SELECT count(*) FROM users WHERE id IN ('u3', 'u6', 'u8'))"
    ).fetchone()
    assert tuple(present) == (3, "team_lead", "team_lead", 3), (
        "DB-10c needs the seed loaded (python -m app.seed)"
    )
    todo_sql = (
        "INSERT INTO todos (id, team_id, title, owner_id, due_date, done_at, created_at, source_issue_id,"
        " created_in_meeting_id) VALUES (%s, %s, 'X', %s, '2026-11-18', NULL, %s, 'i1', NULL)"
    )
    issue_sql = (
        "INSERT INTO issues (id, team_id, title, owner_id, priority, created_at, solved_at, resolution_note,"
        " source_measurable_id, source_week_start, solved_in_meeting_id)"
        " VALUES (%s, %s, 'X', %s, NULL, %s, NULL, NULL, 'm1', %s, NULL)"
    )
    # m1 has no linked Issue for these weeks in the seed; control and negative use different weeks.
    with accepts():
        db.execute(todo_sql, ["t_dbt_ok", "team_lead", "u3", T0])
        db.execute(issue_sql, ["i_dbt_ok", "team_lead", "u3", T0, date(2026, 10, 12)])
    with rejects(ForeignKeyViolation):
        db.execute(todo_sql, ["t_dbt_x", "team_sales", "u6", T0])
    with rejects(ForeignKeyViolation):
        db.execute(issue_sql, ["i_dbt_x", "team_ops", "u8", T0, date(2026, 10, 19)])


# ================================================================ DB-11: one rating per (meeting, user)


def test_DB_11_second_rating_row_for_same_meeting_and_user_is_rejected(rows, world, rejects, accepts) -> None:
    with accepts():
        rows.rating(rating=8)
        rows.rating(user_id=world.admin, rating=9)  # another user may rate the same meeting
    with rejects(UniqueViolation):
        rows.rating(rating=9)


# ================================================================ DB-12+: the rest of contracts.md section 3


@pytest.mark.parametrize(
    "goal",
    [
        {"goal_type": "at_least", "goal_value": None},
        {"goal_type": "at_most", "goal_value": None},
        {"goal_type": "exactly", "goal_value": None},
        {"goal_type": "at_least", "goal_value": Decimal(10), "goal_min": Decimal(1)},
        {"goal_type": "at_most", "goal_value": Decimal(10), "goal_max": Decimal(20)},
        {"goal_type": "between", "goal_value": None, "goal_min": None, "goal_max": Decimal(4)},
        {"goal_type": "between", "goal_value": None, "goal_min": Decimal(2), "goal_max": None},
        {"goal_type": "between", "goal_value": Decimal(3), "goal_min": Decimal(2), "goal_max": Decimal(4)},
    ],
    ids=[
        "at_least-no-value",
        "at_most-no-value",
        "exactly-no-value",
        "at_least-with-min",
        "at_most-with-max",
        "between-no-min",
        "between-no-max",
        "between-with-value",
    ],
)
def test_DB_12_goal_columns_must_match_goal_type(rows, rejects, goal: dict[str, Any]) -> None:
    with rejects(CheckViolation):
        rows.measurable(**goal)


@pytest.mark.parametrize(
    "goal",
    [
        {"goal_type": "at_least", "goal_value": Decimal(10)},
        {"goal_type": "at_most", "goal_value": Decimal("3.0")},
        {"goal_type": "exactly", "goal_value": Decimal(1)},
        {"goal_type": "between", "goal_value": None, "goal_min": Decimal(2), "goal_max": Decimal(4)},
        {"goal_type": "between", "goal_value": None, "goal_min": Decimal(5), "goal_max": Decimal(5)},
    ],
    ids=["at_least", "at_most", "exactly", "between", "between-min=max"],
)
def test_DB_12b_valid_goal_shapes_are_accepted(rows, accepts, goal: dict[str, Any]) -> None:
    with accepts():
        rows.measurable(**goal)


@pytest.mark.parametrize(
    "source",
    [
        {"source_measurable_id": "<measurable_a>", "source_week_start": None},
        {"source_measurable_id": None, "source_week_start": MONDAY},
    ],
    ids=["measurable-without-week", "week-without-measurable"],
)
def test_DB_13_issue_source_columns_are_both_set_or_both_null(
    rows, world, rejects, source: dict[str, Any]
) -> None:
    if source["source_measurable_id"] == "<measurable_a>":
        source = {**source, "source_measurable_id": world.measurable_a}
    with rejects(CheckViolation):
        rows.issue(**source)


@pytest.mark.parametrize("title", ["", " ", "   "], ids=["empty", "space", "spaces"])
@pytest.mark.parametrize("kind", ["issue", "todo"])
def test_DB_14_blank_title_is_rejected(rows, rejects, accepts, kind: str, title: str) -> None:
    insert = getattr(rows, kind)
    with accepts():
        insert(title="x")
    with rejects(CheckViolation):
        insert(title=title)


@pytest.mark.parametrize("kind", ["issue", "todo"])
def test_DB_14b_null_title_is_rejected(rows, rejects, kind: str) -> None:
    with rejects(NotNullViolation, CheckViolation):
        getattr(rows, kind)(title=None)


def test_DB_15_meeting_cannot_end_before_it_starts(rows, rejects, accepts) -> None:
    with accepts():
        rows.meeting(started_at=T1, ended_at=T1)  # equal is allowed (>=)
    with rejects(CheckViolation):
        rows.meeting(started_at=T1, ended_at=T0)


def test_DB_16_app_clock_holds_a_single_row(db, rejects, accepts) -> None:
    with rejects(CheckViolation):
        db.execute("INSERT INTO app_clock (id, base_instant, wall_anchor) VALUES (2, %s, %s)", [T0, T0])
    with accepts():
        db.execute("DELETE FROM app_clock")
        db.execute("INSERT INTO app_clock (id, base_instant, wall_anchor) VALUES (1, %s, %s)", [T0, T0])
    with rejects(UniqueViolation):
        db.execute("INSERT INTO app_clock (id, base_instant, wall_anchor) VALUES (1, %s, %s)", [T1, T1])


def test_DB_16b_clock_advance_reads_the_wall_clock_once(database_url, monkeypatch) -> None:
    """INT-4: advance(n) moves the projection by exactly n seconds. With a fake wall clock that ticks one
    second per reading, a second reading inside advance() would lose that second, and now() after
    advance(0) would be behind the pre-advance projection (readers would see time go backwards).
    Runs in a transaction that is rolled back, so the shared clock row is untouched."""
    from datetime import timedelta

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app import clock
    from app.config import sqlalchemy_url

    ticks = iter(range(10_000))
    start = datetime(2030, 1, 1, tzinfo=UTC)
    readings: list[datetime] = []

    def fake_wall() -> datetime:
        readings.append(start + timedelta(seconds=next(ticks)))
        return readings[-1]

    monkeypatch.setattr(clock, "wall_now", fake_wall)
    engine = create_engine(sqlalchemy_url(database_url))
    try:
        with Session(engine) as s, s.begin():
            base, anchor_at = s.execute(
                sql_text("SELECT base_instant, wall_anchor FROM app_clock WHERE id = 1")
            ).one()
            before = clock.now(s)
            clock.advance(s, 0)
            after = clock.now(s)
            assert after >= before, "advance(0) moved now() backwards"
            expected = clock.project(base, anchor_at, readings[-1])
            assert after == expected, "advance(0) must not change the clock"
            clock.advance(s, 90)
            after_90 = clock.now(s)
            assert after_90 == clock.project(base, anchor_at, readings[-1]) + timedelta(seconds=90)
            s.rollback()
    finally:
        engine.dispose()


def test_DB_17_user_email_is_unique(rows, world, rejects) -> None:
    with rejects(UniqueViolation):
        rows.user(email=f"{world.member}@dbt.test")


@pytest.mark.parametrize("kind", ["membership", "attendee"])
def test_DB_18_duplicate_membership_or_attendee_is_rejected(rows, world, rejects, accepts, kind: str) -> None:
    insert = getattr(rows, kind)
    over = {"user_id": world.admin}
    with accepts():
        insert(**over)
    with rejects(UniqueViolation):
        insert(**over)


TIMESTAMPTZ = "timestamp with time zone"
COLUMN_TYPES = {
    ("scores", "week_start"): {"date"},
    ("scores", "value"): {"numeric"},
    ("measurables", "goal_value"): {"numeric"},
    ("measurables", "goal_min"): {"numeric"},
    ("measurables", "goal_max"): {"numeric"},
    ("milestones", "due_date"): {"date"},
    ("issues", "created_at"): {TIMESTAMPTZ},
    ("issues", "solved_at"): {TIMESTAMPTZ},
    ("issues", "source_week_start"): {"date"},
    ("issues", "priority"): {"smallint", "integer", "bigint"},
    ("todos", "due_date"): {"date"},
    ("todos", "done_at"): {TIMESTAMPTZ},
    ("todos", "created_at"): {TIMESTAMPTZ},
    ("meetings", "started_at"): {TIMESTAMPTZ},
    ("meetings", "ended_at"): {TIMESTAMPTZ},
    ("meetings", "section_started_at"): {TIMESTAMPTZ},
    ("meeting_attendees", "joined_at"): {TIMESTAMPTZ},
    ("meeting_ratings", "rating"): {"smallint", "integer", "bigint"},
    ("meeting_ratings", "updated_at"): {TIMESTAMPTZ},
    ("app_clock", "base_instant"): {TIMESTAMPTZ},
    ("app_clock", "wall_anchor"): {TIMESTAMPTZ},
    ("sessions", "created_at"): {TIMESTAMPTZ},
    ("sessions", "revoked_at"): {TIMESTAMPTZ},
}


def test_DB_19_timestamps_are_timestamptz_dates_are_date_scores_are_numeric(db) -> None:
    # PLAT-4: instants stored as UTC timestamptz; due dates and week starts are plain dates; no float scores.
    got = {
        (t, c): ty
        for t, c, ty in db.execute(
            "SELECT table_name, column_name, data_type FROM information_schema.columns"
            " WHERE table_schema = current_schema()"
        )
    }
    wrong = {k: got.get(k, "<missing>") for k, allowed in COLUMN_TYPES.items() if got.get(k) not in allowed}
    assert wrong == {}


def test_DB_19b_seed_timestamps_are_utc_instants(db) -> None:
    # t11 done at 2026-11-02T05:30Z regardless of the session time zone.
    db.execute("SET LOCAL TIME ZONE 'America/Chicago'")
    row = db.execute("SELECT done_at FROM todos WHERE id = 't11'").fetchone()
    assert row is not None, "seed must be loaded"
    assert row[0] == datetime(2026, 11, 2, 5, 30, tzinfo=UTC)


# ================================================================ DB-20: NOT NULL by default (contracts.md 3)

# Every column contracts.md section 3 lists without "null". (kind = Rows builder, column)
NOT_NULL_COLUMNS: list[tuple[str, str]] = [
    ("company", "id"),
    ("company", "name"),
    ("company", "timezone"),
    ("team", "id"),
    ("team", "company_id"),
    ("team", "name"),
    ("user", "id"),
    ("user", "name"),
    ("user", "email"),
    ("user", "role"),
    ("membership", "user_id"),
    ("membership", "team_id"),
    ("measurable", "id"),
    ("measurable", "team_id"),
    ("measurable", "name"),
    ("measurable", "owner_id"),
    ("measurable", "unit"),
    ("measurable", "goal_type"),
    ("score", "measurable_id"),
    ("score", "week_start"),
    ("score", "value"),
    ("rock", "id"),
    ("rock", "team_id"),
    ("rock", "title"),
    ("rock", "owner_id"),
    ("rock", "quarter"),
    ("rock", "status"),
    ("milestone", "id"),
    ("milestone", "rock_id"),
    ("milestone", "title"),
    ("milestone", "due_date"),
    ("milestone", "done"),
    ("issue", "id"),
    ("issue", "team_id"),
    ("issue", "title"),
    ("issue", "owner_id"),
    ("issue", "created_at"),
    ("todo", "id"),
    ("todo", "team_id"),
    ("todo", "title"),
    ("todo", "owner_id"),
    ("todo", "due_date"),
    ("todo", "created_at"),
    ("meeting", "id"),
    ("meeting", "team_id"),
    ("meeting", "facilitator_id"),
    ("meeting", "started_at"),
    ("meeting", "section"),
    ("meeting", "section_started_at"),
    ("attendee", "meeting_id"),
    ("attendee", "user_id"),
    ("attendee", "joined_at"),
    ("rating", "meeting_id"),
    ("rating", "user_id"),
    ("rating", "rating"),
    ("rating", "updated_at"),
    ("clock", "id"),
    ("clock", "base_instant"),
    ("clock", "wall_anchor"),
    ("session", "id"),
    ("session", "user_id"),
    ("session", "created_at"),
]
# A control that differs from the NULL row only in that column, and never collides with `world` rows.
NOT_NULL_BASE: dict[str, dict[str, Any]] = {"membership": {"user_id": "<admin>"}}


@pytest.mark.parametrize(("kind", "column"), NOT_NULL_COLUMNS, ids=[f"{k}.{c}" for k, c in NOT_NULL_COLUMNS])
def test_DB_20_listed_columns_are_not_null(db, rows, world, rejects, kind: str, column: str) -> None:
    base = {k: (world.admin if v == "<admin>" else v) for k, v in NOT_NULL_BASE.get(kind, {}).items()}
    insert = getattr(rows, kind)
    with db.transaction(force_rollback=True):  # passing control, undone so the NULL row cannot collide
        if kind == "clock":
            db.execute("DELETE FROM app_clock")
        insert(**base)
    if kind == "clock":
        db.execute("DELETE FROM app_clock")
    with rejects(NotNullViolation, CheckViolation):
        insert(**{**base, column: None})


def test_DB_20b_nullable_columns_accept_null(rows, world, accepts) -> None:
    """Positive control: the columns contracts.md marks "null" do take NULL (the builders insert them)."""
    with accepts():
        rows.measurable(goal_type="between", goal_value=None, goal_min=Decimal(1), goal_max=Decimal(2))
        rows.issue(priority=None, solved_at=None, resolution_note=None, solved_in_meeting_id=None)
        rows.todo(done_at=None, source_issue_id=None, created_in_meeting_id=None)
        rows.meeting(ended_at=None, team_id=world.team_b)
        rows.session(revoked_at=None)


# ================================================================ DB-22: role invariants (migration 0002)
# Brief 2.4/2.7: only an Admin, or a Team Member of the team, owns items, facilitates or rates; a rating
# belongs to an attendee. Each refusal is paired with an accepted control that differs only in the user.


def test_DB_22a_rating_by_a_non_attendee_is_rejected(rows, world, rejects, accepts) -> None:
    with rejects(ForeignKeyViolation):
        rows.rating(attend=False)
    with accepts():
        rows.rating()  # the same user once they attend


def test_DB_22b_observer_cannot_rate_even_as_an_attendee(rows, world, rejects, accepts) -> None:
    with rejects(CheckViolation):
        rows.rating(user_id=world.observer)
    with accepts():
        rows.rating(user_id=world.member)


def test_DB_22c_observer_cannot_facilitate(rows, world, rejects, accepts) -> None:
    # team_b has no active meeting (meeting_a in team_a has ended): only the facilitator differs.
    with rejects(CheckViolation):
        rows.meeting(team_id=world.team_b, facilitator_id=world.observer)
    with accepts():
        rows.meeting(team_id=world.team_b, facilitator_id=world.member)


@pytest.mark.parametrize("kind", ["issue", "todo", "rock", "measurable"])
def test_DB_22d_observer_cannot_own(rows, world, rejects, accepts, kind: str) -> None:
    build = getattr(rows, kind)
    with rejects(CheckViolation):
        build(owner_id=world.observer)
    with accepts():
        build(owner_id=world.member)


@pytest.mark.parametrize("kind", ["issue", "todo"])
def test_DB_22e_team_member_cannot_own_in_a_team_they_are_not_in_but_an_admin_can(
    rows, world, rejects, accepts, kind: str
) -> None:
    team_c = rows.team()  # the member belongs to team_a and team_b only
    build = getattr(rows, kind)
    with rejects(CheckViolation):
        build(team_id=team_c, owner_id=world.member)
    with accepts():
        build(team_id=team_c, owner_id=world.admin)  # INT-6: any Admin, member or not


def test_DB_22f_reassigning_an_owner_to_an_observer_is_rejected(db, world, rejects, accepts) -> None:
    with rejects(CheckViolation):
        db.execute("UPDATE issues SET owner_id = %s WHERE id = %s", [world.observer, world.issue_a])
    with accepts():
        db.execute("UPDATE issues SET owner_id = %s WHERE id = %s", [world.admin, world.issue_a])


# ================================================================ DB-21: migrations (contracts.md 3)

CONTRACT_TABLES = {
    "companies",
    "teams",
    "users",
    "memberships",
    "measurables",
    "scores",
    "rocks",
    "milestones",
    "issues",
    "todos",
    "meetings",
    "meeting_attendees",
    "meeting_ratings",
    "app_clock",
    "sessions",
}


def _with_dbname(url: str, dbname: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path="/" + dbname))


def _app_schema(url: str) -> tuple[set[str], set[str]]:
    with psycopg.connect(url, autocommit=True) as conn:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
        }
        types = {
            r[0]
            for r in conn.execute(
                "SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace"
                " WHERE n.nspname = 'public' AND t.typtype IN ('e', 'd')"
            )
        }
    return tables, types


@pytest.mark.timeout(600)
def test_DB_21_migrations_upgrade_downgrade_upgrade_and_no_drift(database_url, run_backend) -> None:
    base_name = conninfo_to_dict(database_url)["dbname"]
    scratch = f"{base_name}_migrations"
    scratch_url = _with_dbname(database_url, scratch)
    drop = sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(scratch))
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(drop)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(scratch)))
    try:

        def alembic(*args: str) -> None:
            proc = run_backend("alembic", *args, database_url=scratch_url)
            assert proc.returncode == 0, (
                f"alembic {' '.join(args)} exited {proc.returncode}\n"
                f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
            )

        alembic("upgrade", "head")
        tables, _ = _app_schema(scratch_url)
        assert tables >= CONTRACT_TABLES, f"missing after upgrade: {sorted(CONTRACT_TABLES - tables)}"

        alembic("downgrade", "base")
        tables, types = _app_schema(scratch_url)
        assert tables - {"alembic_version"} == set(), f"left behind by downgrade: {sorted(tables)}"
        assert types == set(), f"enum/domain types left behind by downgrade: {sorted(types)}"

        alembic("upgrade", "head")
        assert _app_schema(scratch_url)[0] >= CONTRACT_TABLES
        alembic("check")  # the models and the migrations agree (no autogenerate drift)
    finally:
        with psycopg.connect(database_url, autocommit=True) as admin:
            admin.execute(drop)


@pytest.mark.timeout(600)
def test_DB_21b_migration_0003_turns_seeded_windows_into_links(database_url, run_backend) -> None:
    """INT-1: a database seeded before 0003 (meetings with links_recorded = false, unlinked rows) gets
    exactly the links the old read-time window gave: same team, closed [started_at, ended_at], ended
    meetings only; a meeting that already recorded links, and rows already linked, are left alone."""
    base_name = conninfo_to_dict(database_url)["dbname"]
    scratch = f"{base_name}_backfill"
    scratch_url = _with_dbname(database_url, scratch)
    drop = sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(scratch))
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(drop)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(scratch)))
    try:
        for target in ("0002", "head"):
            if target == "head":
                with psycopg.connect(scratch_url, autocommit=True) as c:
                    c.execute(
                        """
                        INSERT INTO companies VALUES ('co', 'Co', 'America/Chicago');
                        INSERT INTO teams VALUES ('ta', 'co', 'A'), ('tb', 'co', 'B');
                        INSERT INTO users (id, name, email, role)
                          VALUES ('u', 'U', 'u@x.test', 'team_member');
                        INSERT INTO memberships VALUES ('u', 'ta'), ('u', 'tb');
                        INSERT INTO meetings (id, team_id, facilitator_id, started_at, ended_at, section,
                                              section_started_at, links_recorded) VALUES
                          ('mt_seed', 'ta', 'u', '2026-11-04 15:00Z', '2026-11-04 16:00Z', 'conclude',
                           '2026-11-04 15:50Z', false),
                          ('mt_app', 'tb', 'u', '2026-11-04 15:00Z', '2026-11-04 16:00Z', 'conclude',
                           '2026-11-04 15:50Z', true),
                          ('mt_open', 'ta', 'u', '2026-11-05 15:00Z', NULL, 'ids',
                           '2026-11-05 15:05Z', false);
                        INSERT INTO issues (id, team_id, title, owner_id, created_at, solved_at,
                                            resolution_note) VALUES
                          ('i_start', 'ta', 'x', 'u', '2026-11-01Z', '2026-11-04 15:00Z', 'n'),
                          ('i_after', 'ta', 'x', 'u', '2026-11-01Z', '2026-11-04 16:00:01Z', 'n'),
                          ('i_app', 'tb', 'x', 'u', '2026-11-01Z', '2026-11-04 15:30Z', 'n'),
                          ('i_open_mt', 'ta', 'x', 'u', '2026-11-01Z', '2026-11-05 15:30Z', 'n');
                        INSERT INTO todos (id, team_id, title, owner_id, due_date, created_at) VALUES
                          ('t_end', 'ta', 'x', 'u', '2026-11-11', '2026-11-04 16:00Z'),
                          ('t_before', 'ta', 'x', 'u', '2026-11-11', '2026-11-04 14:59:59Z'),
                          ('t_other_team', 'tb', 'x', 'u', '2026-11-11', '2026-11-04 15:30Z');
                        """
                    )
            proc = run_backend("alembic", "upgrade", target, database_url=scratch_url)
            assert proc.returncode == 0, proc.stderr
        with psycopg.connect(scratch_url, autocommit=True) as c:
            issues = dict(c.execute("SELECT id, solved_in_meeting_id FROM issues").fetchall())
            todos = dict(c.execute("SELECT id, created_in_meeting_id FROM todos").fetchall())
            columns = {r[0] for r in c.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'meetings'"
            )}
        assert issues == {"i_start": "mt_seed", "i_after": None, "i_app": None, "i_open_mt": None}
        assert todos == {"t_end": "mt_seed", "t_before": None, "t_other_team": None}
        assert "links_recorded" not in columns
    finally:
        with psycopg.connect(database_url, autocommit=True) as admin:
            admin.execute(drop)
