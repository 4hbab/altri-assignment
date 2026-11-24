"""The rules report (REP-1, REP-2): RT-21, RT-22, RT-23, REP-03, and the CLI.

`app.rules_report.build_report(now)` reads the freshly seeded database and must equal the committed
answer key at the default now (RT-21) and the independent oracle at every REPORT_DATES instant in
scripts/verify.sh (RT-22).
Types are strict: 8.0 is not 8, and 1 is not True, because the grader reads JSON values.
"""

from __future__ import annotations

import copy
import json
import re
import time
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
import pytest

from app.rules_report import build_report

pytestmark = [pytest.mark.report, pytest.mark.usefixtures("seeded")]

SEED_NOW = "2026-11-11T15:00:00Z"
CHICAGO = ZoneInfo("America/Chicago")

# Copied from scripts/verify.sh (REPORT_DATES). test_RT_22b fails if the two lists drift apart.
REPORT_DATES = [
    "2026-11-11T15:00:00Z",  # seed default
    "2026-11-11T05:59:00Z",  # still Nov 10 local
    "2026-11-11T06:00:00Z",  # Nov 11 00:00 local
    "2026-11-16T05:59:59Z",  # last second of week Nov 9
    "2026-11-16T06:00:00Z",  # week Nov 16 begins
    "2026-10-26T04:59:00Z",  # last minute of week Oct 19 (CDT side of DST)
    "2026-10-26T05:00:00Z",  # Mon Oct 26 00:00 CDT
    "2026-11-02T05:30:00Z",  # the instant t11 was done (DST night, mt2 not held yet)
    "2026-11-04T15:50:00Z",  # mid-mt2 (INT-2)
    "2027-01-04T15:00:00Z",  # next quarter (INT-12)
    "2027-01-20T15:00:00Z",  # mt1's reviewed week (Oct 19) is outside the 13-week window
    "2027-02-01T15:00:00Z",  # mt1's and mt2's reviewed weeks are both outside the window
]

TEAM_KEYS = {"measurable_status", "todo_completion", "overdue_todos", "rocks", "issue_order", "meetings"}
MEETING_KEYS = {
    "scorecard_week",
    "measurable_status",
    "issues_solved",
    "todos_created",
    "attendee_ids",
    "rating",
}
COMPLETION_KEYS = {"due", "done", "rate_percent", "meets_target"}
STATUSES = {"on_track", "off_track", "pending"}
ROCK_STATUSES = {"on_track", "off_track", "complete"}
NOW_FORMAT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def report_at(now: str) -> dict[str, Any]:
    report = build_report(utc(now))
    assert isinstance(report, dict)
    return report


def window(now: str) -> list[str]:
    """The 13 week_starts ending with the current week, computed independently of the app."""
    local = utc(now).astimezone(CHICAGO).date()
    current = local - timedelta(days=local.weekday())
    return [(current - timedelta(weeks=i)).isoformat() for i in range(12, -1, -1)]


# ================================================================ RT-21: the answer key


def test_RT_21_report_at_default_now_equals_the_answer_key_exactly(fixture_report, assert_same) -> None:
    assert_same(fixture_report, report_at(SEED_NOW))


def test_RT_21b_report_is_plain_json_and_round_trips(fixture_report, assert_same) -> None:
    report = report_at(SEED_NOW)
    text = json.dumps(report)  # no Decimal, date or datetime objects may survive into the report
    assert_same(fixture_report, json.loads(text))
    assert '"rating": 8.0' in text and '"rating": 8.3' in text


# ======================================================== RT-22: the oracle at every REPORT_DATES instant


@pytest.mark.parametrize("now", REPORT_DATES)
def test_RT_22_report_equals_the_oracle(now: str, oracle, assert_same) -> None:
    assert_same(oracle(now), report_at(now))


def test_RT_22b_report_dates_match_verify_sh(verify_report_dates) -> None:
    assert verify_report_dates == REPORT_DATES


def test_RT_22c_report_has_no_hidden_state_between_calls(assert_same) -> None:
    # Out-of-order calls give the same answer as in-order ones (no caching of "now" or of derived values).
    first = report_at("2027-01-04T15:00:00Z")
    report_at("2026-10-26T04:59:00Z")
    assert_same(first, report_at("2027-01-04T15:00:00Z"))


# ======================================================== RT-23: seeded meeting summaries (INT-1, INT-3)

MT1 = {
    "scorecard_week": "2026-10-19",
    "measurable_status": {
        "m1": "on_track",
        "m2": "on_track",
        "m3": "on_track",
        "m4": "on_track",
        "m5": "off_track",
    },
    "issues_solved": ["i7"],
    "todos_created": ["t20"],
    "attendee_ids": ["u1", "u2", "u3", "u4", "u5"],
    "rating": 8.0,
}
MT2 = {
    "scorecard_week": "2026-10-26",
    "measurable_status": {
        "m1": "off_track",
        "m2": "on_track",
        "m3": "on_track",
        "m4": "off_track",
        "m5": "on_track",
    },
    "issues_solved": ["i6"],
    "todos_created": ["t30"],
    "attendee_ids": ["u1", "u2", "u3", "u4", "u5"],
    "rating": 8.3,
}


def test_RT_23_mt1_and_mt2_summaries(assert_same) -> None:
    teams = report_at(SEED_NOW)["teams"]
    assert_same({"mt1": MT1, "mt2": MT2}, teams["team_lead"]["meetings"])
    assert_same({}, teams["team_sales"]["meetings"])
    assert_same({}, teams["team_ops"]["meetings"])


def test_RT_23b_meeting_not_yet_ended_is_absent(assert_same) -> None:
    # INT-2: at 2026-11-04T15:50Z mt2 is still running (ends 16:20Z), so only mt1 is reported.
    assert_same({"mt1": MT1}, report_at("2026-11-04T15:50:00Z")["teams"]["team_lead"]["meetings"])
    # and at the moment it ends (ended_at <= now) it is included
    assert_same({"mt1": MT1, "mt2": MT2}, report_at("2026-11-04T16:20:00Z")["teams"]["team_lead"]["meetings"])


# ======================================================== REP-03: format rules from the starter README


def _check_format(report: dict[str, Any], now: str, seed: dict[str, Any]) -> None:
    assert set(report) == {"now", "teams"}
    assert isinstance(report["now"], str) and NOW_FORMAT.match(report["now"]), report["now"]
    assert utc(report["now"]) == utc(now)
    assert set(report["teams"]) == {t["id"] for t in seed["teams"]}, "every team"

    weeks = window(now)
    for tid, team in report["teams"].items():
        assert set(team) == TEAM_KEYS, tid
        team_measurables = {m["id"] for m in seed["measurables"] if m["team_id"] == tid}

        # every Measurable x 13 weeks
        assert set(team["measurable_status"]) == team_measurables
        for mid, cells in team["measurable_status"].items():
            assert set(cells) == set(weeks), f"{tid}.{mid}: weeks"
            assert set(cells.values()) <= STATUSES

        # every week in todo_completion, null when nothing is due
        assert set(team["todo_completion"]) == set(weeks), f"{tid}: todo_completion weeks"
        for week, c in team["todo_completion"].items():
            if c is None:
                continue
            assert set(c) == COMPLETION_KEYS, f"{tid}.{week}"
            assert all(type(c[k]) is int for k in ("due", "done", "rate_percent")), c
            assert type(c["meets_target"]) is bool, c
            assert 0 <= c["done"] <= c["due"] and c["due"] > 0, c
            exact = Decimal(c["done"]) * 100 / Decimal(c["due"])
            assert c["rate_percent"] == int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP)), c
            assert c["meets_target"] is (Decimal(c["done"]) / Decimal(c["due"]) >= Decimal("0.9")), c

        # id lists sorted as plain strings, except issue_order
        overdue = team["overdue_todos"]
        assert all(isinstance(x, str) for x in overdue) and overdue == sorted(set(overdue))
        order = team["issue_order"]
        assert all(isinstance(x, str) for x in order) and len(order) == len(set(order))

        for rid, rock in team["rocks"].items():
            assert set(rock) == {"status", "progress_percent"}, rid
            assert rock["status"] in ROCK_STATUSES
            assert type(rock["progress_percent"]) is int and 0 <= rock["progress_percent"] <= 100

        for mtid, mt in team["meetings"].items():
            assert set(mt) == MEETING_KEYS, mtid
            assert date.fromisoformat(mt["scorecard_week"]).weekday() == 0
            assert set(mt["measurable_status"]) == team_measurables
            assert set(mt["measurable_status"].values()) <= STATUSES
            for key in ("issues_solved", "todos_created", "attendee_ids"):
                ids = mt[key]
                assert all(isinstance(x, str) for x in ids) and ids == sorted(set(ids)), f"{mtid}.{key}"
            rating = mt["rating"]
            if rating is not None:
                assert type(rating) is float, (
                    f"{mtid}: rating must be a JSON number with one decimal, got {rating!r}"
                )
                assert Decimal(repr(rating)).as_tuple().exponent >= -1, rating  # at most one decimal
                assert re.search(r'"rating": \d+\.\d\b', json.dumps({"rating": rating}))


@pytest.mark.parametrize("now", REPORT_DATES)
def test_REP_03_report_format(now: str, seed) -> None:
    _check_format(report_at(now), now, seed)


def test_REP_03b_week_keys_are_in_ascending_order() -> None:
    # Not required by JSON semantics, but the README lists weeks oldest to newest; keep diffs readable.
    team = report_at(SEED_NOW)["teams"]["team_lead"]
    assert list(team["measurable_status"]["m1"]) == window(SEED_NOW)
    assert list(team["todo_completion"]) == window(SEED_NOW)


# ================================================================ CLI: python -m app.rules_report (REP-1)


@pytest.mark.parametrize("now", [SEED_NOW, "2026-11-02T05:30:00Z", "2027-01-04T15:00:00Z"])
def test_REP_01b_cli_prints_build_report_for_app_now(now: str, run_cli, assert_same) -> None:
    out = run_cli("app.rules_report", app_now=now).stdout
    assert out.startswith('{\n  "'), "JSON with indent 2"
    assert_same(json.loads(json.dumps(report_at(now))), json.loads(out))
    assert json.loads(out)["now"] == now


def test_REP_01c_cli_defaults_to_the_seed_now(run_cli, fixture_report, assert_same) -> None:
    out = run_cli("app.rules_report", app_now=None).stdout
    assert_same(fixture_report, json.loads(out))


def test_REP_01d_cli_reseed_flag_reloads_the_seed_first(run_cli, oracle, assert_same, database_url) -> None:
    # Dirty the database the way a test session would, then ask for a report on a freshly seeded database.
    now = "2026-11-16T06:00:00Z"
    try:
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute("UPDATE todos SET done_at = NULL WHERE id = 't28'")
            conn.execute("UPDATE issues SET priority = 1 WHERE id = 'i2'")
        out = run_cli("app.rules_report", "--reseed", app_now=now).stdout
        assert_same(oracle(now), json.loads(out))
    finally:
        run_cli("app.seed", "--reset")


def test_REP_01f_cli_reseed_leaves_the_database_unchanged(run_cli, oracle, assert_same, database_url) -> None:
    # The report runs on a freshly seeded database (REP-01d) without resetting a running demo: its data
    # and its clock anchor are exactly as before (the reseed happens in a transaction that is rolled back).
    now = "2026-12-01T15:00:00Z"
    try:
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute("UPDATE todos SET done_at = NULL WHERE id = 't28'")
            conn.execute("UPDATE issues SET priority = 1 WHERE id = 'i2'")
            clock_before = conn.execute("SELECT * FROM app_clock").fetchall()
        out = run_cli("app.rules_report", "--reseed", app_now=now).stdout
        assert_same(oracle(now), json.loads(out))
        with psycopg.connect(database_url, autocommit=True) as conn:
            assert conn.execute("SELECT done_at FROM todos WHERE id = 't28'").fetchone() == (None,)
            assert conn.execute("SELECT priority FROM issues WHERE id = 'i2'").fetchone() == (1,)
            assert conn.execute("SELECT * FROM app_clock").fetchall() == clock_before
    finally:
        run_cli("app.seed", "--reset")


def test_REP_01g_cli_reseed_waits_out_a_lock_held_by_a_running_api(
    run_cli, oracle, assert_same, database_url
) -> None:
    # A request of a running API holds a lock longer than one lock_timeout: the reseed times out, retries
    # and still prints the fresh-seed report once the lock is released.
    import threading

    locked = threading.Event()

    def hold_lock() -> None:
        with psycopg.connect(database_url) as conn:
            conn.execute("LOCK TABLE issues IN ACCESS SHARE MODE")
            locked.set()
            time.sleep(4)  # > RESET_LOCK_TIMEOUT (3 s)

    holder = threading.Thread(target=hold_lock)
    holder.start()
    try:
        assert locked.wait(10)
        out = run_cli("app.rules_report", "--reseed", app_now=SEED_NOW).stdout
        assert_same(oracle(SEED_NOW), json.loads(out))
    finally:
        holder.join()


def test_REP_01e_report_reads_the_live_database_not_seed_json(
    oracle, oracle_on, seed, assert_same, run_cli, database_url
) -> None:
    # A direct change in the database (no reseed) must show up: build_report reads rows, not seed.json.
    # t29 (due Sun Nov 8) done at 2026-11-09T05:00Z = Nov 8 23:00 local -> week Nov 2 becomes 10/10.
    changed = copy.deepcopy(seed)
    [t29] = [t for t in changed["todos"] if t["id"] == "t29"]
    t29["done_at"] = "2026-11-09T05:00:00Z"
    try:
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute("UPDATE todos SET done_at = '2026-11-09T05:00:00Z' WHERE id = 't29'")
        report = report_at(SEED_NOW)
        assert_same(oracle_on(changed, SEED_NOW), report)
        assert report["teams"]["team_lead"]["todo_completion"]["2026-11-02"] == {
            "due": 10,
            "done": 10,
            "rate_percent": 100,
            "meets_target": True,
        }
        assert oracle(SEED_NOW)["teams"]["team_lead"]["todo_completion"]["2026-11-02"]["done"] == 9
    finally:
        run_cli("app.seed", "--reset")
