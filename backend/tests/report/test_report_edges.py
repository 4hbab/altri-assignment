"""Report edges the seed cannot reach (code review of 97ef7d5).

The seed's meetings start mid-afternoon, no seed row sits on a meeting boundary, and no seed row carries a
stored meeting id, so RT-21..23 cannot tell these readings apart:
- INT-3 near local midnight: the reviewed week comes from the local (America/Chicago) date of `started_at`,
  never the UTC date (RT-23c).
- INT-1: a meeting's records are exactly the rows linked by `solved_in_meeting_id` /
  `created_in_meeting_id`, even outside its window; an unlinked row inside the window is not one (RT-23d).
  The seed derives the seeded meetings' links from their closed windows (RT-23e, tests/unit).
- INT-2: a record created exactly at `now` exists; an active meeting is not in `meetings` (RT-23d).

Each test inserts its rows inside a transaction that is always rolled back, then computes the report on that
same connection, so the shared test database is left untouched. Expected values are derived by hand from
the brief and seed.json (comments say how), never from the app.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, text

from app.config import Settings
from app.db import make_engine
from app.rules_report import compute_report

pytestmark = [pytest.mark.report, pytest.mark.usefixtures("seeded")]

NOW = datetime(2026, 11, 11, 15, 0, tzinfo=UTC)


@pytest.fixture
def conn() -> Iterator[Connection]:
    engine = make_engine(Settings(database_url=os.environ["DATABASE_URL"]))
    try:
        with engine.connect() as c:
            tx = c.begin()
            try:
                yield c
            finally:
                tx.rollback()
    finally:
        engine.dispose()


def _meeting(c: Connection, mid: str, team: str, start: str, end: str | None, facilitator: str) -> None:
    c.execute(
        text(
            "INSERT INTO meetings (id, team_id, facilitator_id, started_at, ended_at, section, "
            "section_started_at) VALUES (:id, :t, :f, :s, :e, 'conclude', :s)"
        ),
        {"id": mid, "t": team, "f": facilitator, "s": start, "e": end},
    )
    c.execute(
        text("INSERT INTO meeting_attendees (meeting_id, user_id, joined_at) VALUES (:m, :u, :s)"),
        {"m": mid, "u": facilitator, "s": start},
    )


def _todo(c: Connection, tid: str, created: str, meeting: str | None = None) -> None:
    c.execute(
        text(
            "INSERT INTO todos (id, team_id, title, owner_id, due_date, done_at, created_at, "
            "source_issue_id, created_in_meeting_id) "
            "VALUES (:id, 'team_lead', 'Edge to-do', 'u2', '2026-12-01', NULL, :c, NULL, :m)"
        ),
        {"id": tid, "c": created, "m": meeting},
    )


def _issue(
    c: Connection, iid: str, created: str, solved: str | None = None, meeting: str | None = None
) -> None:
    c.execute(
        text(
            "INSERT INTO issues (id, team_id, title, owner_id, priority, created_at, solved_at, "
            "resolution_note, source_measurable_id, source_week_start, solved_in_meeting_id) "
            "VALUES (:id, 'team_lead', 'Edge issue', 'u2', NULL, :c, :s, :n, NULL, NULL, :m)"
        ),
        {"id": iid, "c": created, "s": solved, "n": "Done." if solved else None, "m": meeting},
    )


def _report(c: Connection) -> dict[str, Any]:
    return compute_report(c, NOW)


def test_RT_23c_reviewed_week_uses_the_local_date_of_started_at(conn: Connection) -> None:
    """2026-11-02T05:30Z is Sun Nov 1 23:30 CST: the meeting's week is Oct 26, so it reviews Oct 19
    (a UTC date would say Nov 2 -> Oct 26). 2026-11-09T06:00Z is Mon Nov 9 00:00 CST: it reviews Nov 2."""
    _meeting(conn, "mt_edge_sun", "team_lead", "2026-11-02T05:30:00Z", "2026-11-02T06:00:00Z", "u3")
    _meeting(conn, "mt_edge_mon", "team_lead", "2026-11-09T06:00:00Z", "2026-11-09T06:30:00Z", "u3")
    lead = _report(conn)["teams"]["team_lead"]
    sun, mon = lead["meetings"]["mt_edge_sun"], lead["meetings"]["mt_edge_mon"]
    assert sun["scorecard_week"] == "2026-10-19"
    assert mon["scorecard_week"] == "2026-11-02"
    # Both reviewed weeks are closed at the meeting, so the statuses equal the report's own cells.
    for m, cells in lead["measurable_status"].items():
        assert sun["measurable_status"][m] == cells["2026-10-19"], m
        assert mon["measurable_status"][m] == cells["2026-11-02"], m


def test_RT_23d_only_linked_records_count_and_as_of_now(conn: Connection) -> None:
    """INT-1 and INT-2 on rows the seed does not have: a meeting's records are the ones linked to it, even
    outside its window; an unlinked record inside the window is not part of it."""
    start, end = "2026-11-09T06:00:00Z", "2026-11-09T07:00:00Z"
    _meeting(conn, "mt_edge", "team_lead", start, end, "u3")
    _todo(conn, "t101", start, meeting="mt_edge")  # at started_at, linked
    _todo(conn, "t100", end, meeting="mt_edge")  # at ended_at, linked
    _todo(conn, "t_9", "2026-11-10T09:00:00Z", meeting="mt_edge")  # outside the window, linked by id
    _todo(conn, "t103", "2026-11-09T06:30:00Z")  # inside the window, not linked: not counted
    _issue(conn, "i_0a", "2026-11-01T12:00:00Z", solved="2026-11-10T09:00:00Z", meeting="mt_edge")
    _issue(conn, "i_edge_now", "2026-11-11T15:00:00Z")  # created exactly at now: it exists (INT-2)
    _meeting(conn, "mt_edge_active", "team_sales", "2026-11-11T14:00:00Z", None, "u6")  # still running

    report = _report(conn)
    mt = report["teams"]["team_lead"]["meetings"]["mt_edge"]
    assert mt["issues_solved"] == ["i_0a"]
    # Plain string order: "t100" < "t101" < "t_9" ('1' sorts before '_').
    assert mt["todos_created"] == ["t100", "t101", "t_9"]
    assert mt["attendee_ids"] == ["u3"]
    assert mt["rating"] is None
    # No priority and the newest: last in Issue order, after i4 (seed order i2, i1, i5, i3, i4).
    assert report["teams"]["team_lead"]["issue_order"] == ["i2", "i1", "i5", "i3", "i4", "i_edge_now"]
    assert "mt_edge_active" not in report["teams"]["team_sales"]["meetings"]


def test_REP_01f_cli_reads_a_naive_app_now_as_utc(run_cli, fixture_report, assert_same) -> None:  # type: ignore[no-untyped-def]
    """The brief defines APP_NOW as UTC: a value without `Z` must not crash the report (review of 97ef7d5)."""
    out = run_cli("app.rules_report", app_now="2026-11-11T15:00:00").stdout
    assert_same(fixture_report, json.loads(out))
