"""The rules report (REP-1, REP-2; brief section 2.6, starter README "Rules report format").

    python -m app.rules_report            print build_report(APP_NOW) as JSON (indent 2) to stdout
    python -m app.rules_report --reseed   reload the seed first (`python -m app.seed --reset`), then print:
                                          the brief's "freshly seeded database". Only the JSON goes to stdout.

Every value is computed from the rows in the configured database by the pure rules in app/domain/, read
"as of now" (INT-2, INT-13; see app/queries.py):
- `measurable_status`: every measurable x the 13 weeks ending with the current week (RULE-1);
- `todo_completion`: every one of those weeks, null when nothing is due (RULE-2);
- `overdue_todos`: not done and due before today (RULE-3);
- `rocks`: the current quarter's Rocks only (INT-12), status and progress (RULE-4, RULE-5, INT-5);
- `issue_order`: unsolved Issues in Issue order (RULE-6, INT-7);
- `meetings`: meetings ended by now. `scorecard_week` is the week before the meeting's week (INT-3); Issues
  solved and To-Dos created "during the meeting" are those of the team timestamped within
  [started_at, ended_at], or linked by the stored meeting id columns (INT-1); rating per RULE-7.

The report reads `now` as given (the CLI passes APP_NOW exactly), never the live clock (INT-4).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import Connection

from . import seed as seed_module
from .clock import format_ts
from .config import Settings, get_settings
from .db import make_engine
from .domain.rules import (
    is_overdue,
    measurable_status,
    meeting_rating,
    rock_progress,
    rock_status,
    todo_completion,
)
from .domain.rules import issue_order as order_issues
from .domain.time import current_week, quarter_of, require_aware, scorecard_weeks, today, week_of
from .queries import (
    IssueRow,
    MeasurableRow,
    MeetingRow,
    TodoRow,
    load_ended_meetings,
    load_issues,
    load_measurables,
    load_rocks,
    load_scores,
    load_team_ids,
    load_todos,
)

JSONDict = dict[str, Any]
_ONE_WEEK = timedelta(days=7)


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


def compute_report(conn: Connection, now: datetime) -> JSONDict:
    """The report from an open connection (the caller owns the transaction)."""
    require_aware(now, "now")
    now = now.astimezone(UTC)
    local_today = today(now)
    this_week = current_week(now)
    weeks = scorecard_weeks(now)

    team_ids = load_team_ids(conn)
    measurables = _by_team(load_measurables(conn, team_ids))
    scores = load_scores(conn, team_ids)
    todos = _by_team(load_todos(conn, team_ids, now))
    issues = _by_team(load_issues(conn, team_ids, now))
    rocks = _by_team(load_rocks(conn, team_ids, quarter_of(local_today)))
    meetings = _by_team(load_ended_meetings(conn, team_ids, now))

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
            "todo_completion": {w.isoformat(): _completion(team_todos, w) for w in weeks},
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
                mt.id: _meeting_summary(mt, team_measurables, scores, team_issues, team_todos)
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


def _completion(todos: Sequence[TodoRow], week: date) -> JSONDict | None:
    c = todo_completion((t.facts for t in todos), week)
    if c is None:
        return None
    return {"due": c.due, "done": c.done, "rate_percent": c.rate_percent, "meets_target": c.meets_target}


def _rating_json(value: Decimal | None) -> float | None:
    # JSON has one number type; the README asks for "a number with one decimal". meeting_rating already
    # quantized half up to one decimal (Decimal("8.3")), so float() only changes the representation.
    return None if value is None else float(value)


def _meeting_summary(
    mt: MeetingRow,
    measurables: Sequence[MeasurableRow],
    scores: dict[tuple[str, date], Decimal],
    issues: Sequence[IssueRow],
    todos: Sequence[TodoRow],
) -> JSONDict:
    meeting_week = week_of(mt.started_at)
    reviewed = meeting_week - _ONE_WEEK  # INT-3: the last closed week when the meeting started

    def during(ts: datetime | None) -> bool:
        return ts is not None and mt.started_at <= ts <= mt.ended_at

    return {
        "scorecard_week": reviewed.isoformat(),
        "measurable_status": {
            m.id: measurable_status(m.goal, scores.get((m.id, reviewed)), reviewed, meeting_week)
            for m in measurables
        },
        "issues_solved": sorted(
            i.id
            for i in issues
            if i.solved_at is not None and (during(i.solved_at) or i.solved_in_meeting_id == mt.id)
        ),
        "todos_created": sorted(
            t.id for t in todos if during(t.created_at) or t.created_in_meeting_id == mt.id
        ),
        "attendee_ids": sorted(mt.attendee_ids),
        "rating": _rating_json(meeting_rating(mt.ratings)),
    }


# ------------------------------------------------------------------------------------------ CLI


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.rules_report",
        description="Print the rules report for APP_NOW (default 2026-11-11T15:00:00Z) as JSON.",
    )
    parser.add_argument(
        "--reseed",
        action="store_true",
        help="reload the seed first (truncate and reload, like `python -m app.seed --reset`)",
    )
    args = parser.parse_args(argv)
    settings = Settings()
    if args.reseed:
        # seed.run returns its status line instead of printing it, so stdout stays pure JSON.
        seed_module.run("reset", settings, seed_module.load_seed_file())
    report = build_report(settings.app_now, settings)
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
