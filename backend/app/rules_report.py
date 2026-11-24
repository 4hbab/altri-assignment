"""The rules report (REP-1, REP-2; brief section 2.6, starter README "Rules report format").

    python -m app.rules_report            print build_report(APP_NOW) as JSON (indent 2) to stdout
    python -m app.rules_report --reseed   the same on a freshly seeded database (the brief's wording):
                                          seed and report run in ONE transaction that is rolled back,
                                          so the database keeps its data, sessions and clock (a running
                                          demo is untouched). Only the JSON goes to stdout.

Every value is computed from the rows in the configured database by the pure rules in app/domain/, read
"as of now" (INT-2, INT-13; see app/queries.py):
- `measurable_status`: every measurable x the 13 weeks ending with the current week (RULE-1);
- `todo_completion`: every one of those weeks, null when nothing is due (RULE-2);
- `overdue_todos`: not done and due before today (RULE-3);
- `rocks`: every Rock of the team, whatever its quarter (INT-12), status and progress (RULE-4, RULE-5, INT-5);
- `issue_order`: unsolved Issues in Issue order (RULE-6, INT-7);
- `meetings`: meetings ended by now. `scorecard_week` is the week before the meeting's week (INT-3), with
  its statuses judged from that week's scores even once it has left the 13-week window; Issues solved and
  To-Dos created "during the meeting" per INT-1 (app.summaries: the records linked to the meeting; the
  seed links the seeded meetings' records from their [started_at, ended_at] windows); rating per RULE-7.

The report reads `now` as given (the CLI passes APP_NOW exactly), never the live clock (INT-4).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from . import seed as seed_module
from .clock import format_ts
from .config import Settings, get_settings
from .db import make_engine
from .domain.rules import is_overdue, measurable_status, rock_progress, rock_status
from .domain.rules import issue_order as order_issues
from .domain.time import current_week, require_aware, scorecard_weeks, today
from .queries import (
    load_ended_meetings,
    load_issues,
    load_measurables,
    load_rocks,
    load_scores,
    load_team_ids,
    load_todos,
)
from .summaries import completion_json, meeting_summary, reviewed_week

JSONDict = dict[str, Any]


def build_report(now: datetime, settings: Settings | None = None) -> JSONDict:
    """The README-format report for instant `now`, read from the configured database.

    Uses one short-lived, read-only REPEATABLE READ transaction (a consistent snapshot across the queries)
    that is closed before returning, so no connection is left idle in a transaction.
    """
    require_aware(now, "now")
    now = now.astimezone(UTC)
    engine = make_engine(settings or get_settings())
    try:
        with engine.connect() as conn:
            conn.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)
            with conn.begin():
                return compute_report(conn, now)
    finally:
        engine.dispose()


def build_report_on_fresh_seed(now: datetime, settings: Settings, seed: dict[str, Any]) -> JSONDict:
    """The report for `now` on a freshly seeded database, without changing the database.

    Truncates, reloads the seed and builds the report in one transaction, then rolls it back, so nothing
    persists. While it runs (about a second) the TRUNCATE's locks make a running API's requests wait; a
    lock timeout or a deadlock with an in-flight request is retried, like the test reset.
    """
    require_aware(now, "now")
    engine = make_engine(settings)
    try:
        for attempt in range(1, seed_module.RESET_ATTEMPTS + 1):
            try:
                return _report_in_rolled_back_reseed(engine, now, settings, seed)
            except DBAPIError as exc:
                sqlstate = getattr(exc.orig, "sqlstate", None)
                if sqlstate not in seed_module.RETRYABLE_SQLSTATES or attempt == seed_module.RESET_ATTEMPTS:
                    raise
                time.sleep(0.05 * attempt)
        raise AssertionError("unreachable")
    finally:
        engine.dispose()


def _report_in_rolled_back_reseed(
    engine: Engine, now: datetime, settings: Settings, seed: dict[str, Any]
) -> JSONDict:
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(text(f"SET LOCAL lock_timeout = '{seed_module.RESET_LOCK_TIMEOUT}'"))
            # The Session runs in a savepoint of the connection's transaction and never commits; the
            # report is read inside it, before closing the Session discards the savepoint.
            with Session(bind=conn, join_transaction_mode="create_savepoint") as session:
                seed_module.reset(session, seed, settings.app_now)
                session.flush()
                return compute_report(session.connection(), now.astimezone(UTC))
        finally:
            transaction.rollback()


def compute_report(conn: Connection, now: datetime) -> JSONDict:
    """The report from an open connection (the caller owns the transaction)."""
    require_aware(now, "now")
    now = now.astimezone(UTC)
    local_today = today(now)
    this_week = current_week(now)
    weeks = scorecard_weeks(now)

    team_ids = load_team_ids(conn)
    measurables = _by_team(load_measurables(conn, team_ids))
    ended_meetings = load_ended_meetings(conn, team_ids, now)
    meetings = _by_team(ended_meetings)
    # The window's weeks, plus every meeting's reviewed week: a meeting held long ago reviews a week that
    # has left the 13-week window, and its summary still needs that week's scores (INT-3).
    score_weeks = set(weeks) | {reviewed_week(mt.started_at) for mt in ended_meetings}
    scores = load_scores(conn, team_ids, score_weeks)
    todos = _by_team(load_todos(conn, team_ids, now))
    issues = _by_team(load_issues(conn, team_ids, now))
    rocks = _by_team(load_rocks(conn, team_ids))

    teams: JSONDict = {}
    for tid in team_ids:
        team_measurables = measurables[tid]
        team_todos = todos[tid]
        team_issues = issues[tid]
        teams[tid] = {
            "measurable_status": {
                m.id: {
                    w.isoformat(): measurable_status(m.goal, scores.get((m.id, w)), w, this_week)
                    for w in weeks
                }
                for m in team_measurables
            },
            "todo_completion": {w.isoformat(): completion_json(team_todos, w) for w in weeks},
            "overdue_todos": sorted(
                t.id for t in team_todos if is_overdue(t.due_date, t.done_at, local_today)
            ),
            "rocks": {
                r.id: {
                    "status": (status := rock_status(r.status, r.milestones, local_today)),
                    "progress_percent": rock_progress(status, r.milestones),
                }
                for r in rocks[tid]
            },
            "issue_order": [i.id for i in order_issues(i.facts for i in team_issues if i.solved_at is None)],
            "meetings": {
                mt.id: meeting_summary(mt, team_measurables, scores, team_issues, team_todos)
                for mt in meetings[tid]
            },
        }
    return {"now": format_ts(now), "teams": teams}


class _TeamScoped(Protocol):
    @property
    def team_id(self) -> str: ...


def _by_team[T: _TeamScoped](rows: Sequence[T]) -> defaultdict[str, list[T]]:
    grouped: defaultdict[str, list[T]] = defaultdict(list)
    for row in rows:
        grouped[row.team_id].append(row)
    return grouped


# ------------------------------------------------------------------------------------------ CLI


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.rules_report",
        description="Print the rules report for APP_NOW (default 2026-11-11T15:00:00Z) as JSON.",
    )
    parser.add_argument(
        "--reseed",
        action="store_true",
        help="report on a freshly seeded database (reloaded in a transaction that is rolled back afterwards, "
        "so the database itself is left unchanged)",
    )
    args = parser.parse_args(argv)
    settings = Settings()
    if args.reseed:
        report = build_report_on_fresh_seed(settings.app_now, settings, seed_module.load_seed_file())
    else:
        report = build_report(settings.app_now, settings)
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
