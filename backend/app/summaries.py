"""Computed values shared by the rules report and the API, so each rule lives once (CLAUDE.md).

- `completion_json`: one week's To-Do completion (RULE-2) in the report/API shape.
- `rating_json`: a meeting rating (RULE-7) as a JSON number with one decimal.
- `reviewed_week`: the Scorecard week a meeting reviews (INT-3).
- `solved_during` / `created_during`: the Issues solved and To-Dos created during a meeting (INT-1).
- `meeting_summary`: the report's per-meeting block (starter README "meetings").

The inputs are the as-of-now rows from app/queries.py; nothing here touches the database or the clock.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .domain.rules import measurable_status, meeting_rating, todo_completion
from .domain.time import current_week, last_closed_week
from .queries import IssueRow, MeasurableRow, MeetingRow, TodoRow

JSONDict = dict[str, Any]


def completion_json(todos: Iterable[TodoRow], week: date) -> JSONDict | None:
    c = todo_completion((t.facts for t in todos), week)
    if c is None:
        return None
    return {"due": c.due, "done": c.done, "rate_percent": c.rate_percent, "meets_target": c.meets_target}


def rating_json(value: Decimal | None) -> float | None:
    """JSON has one number type; the README asks for "a number with one decimal". meeting_rating has already
    quantized half up to one decimal (Decimal("8.3")), so float() only changes the representation."""
    return None if value is None else float(value)


def reviewed_week(started_at: datetime) -> date:
    """INT-3: the last closed week at the moment the meeting started (local Monday, DST-aware)."""
    return last_closed_week(started_at)


def _within(ts: datetime | None, start: datetime, end: datetime | None) -> bool:
    # Closed interval [start, end]; an active meeting (end None) is open-ended. The caller has already
    # applied as-of-now, so nothing after `now` reaches here.
    return ts is not None and start <= ts and (end is None or ts <= end)


def solved_during(
    issues: Iterable[IssueRow], meeting_id: str, started_at: datetime, ended_at: datetime | None
) -> list[str]:
    """INT-1: the team's Issues solved within the meeting's window, or linked to it by id. Sorted ids."""
    return sorted(
        i.id
        for i in issues
        if i.solved_at is not None
        and (_within(i.solved_at, started_at, ended_at) or i.solved_in_meeting_id == meeting_id)
    )


def created_during(
    todos: Iterable[TodoRow], meeting_id: str, started_at: datetime, ended_at: datetime | None
) -> list[str]:
    """INT-1: the team's To-Dos created within the meeting's window, or linked to it by id. Sorted ids."""
    return sorted(
        t.id
        for t in todos
        if _within(t.created_at, started_at, ended_at) or t.created_in_meeting_id == meeting_id
    )


def reviewed_statuses(
    started_at: datetime,
    measurables: Sequence[MeasurableRow],
    scores: Mapping[tuple[str, date], Decimal],
) -> dict[str, str]:
    """Each Measurable's status for the reviewed week, judged as of the meeting's week (RULE-1)."""
    week = reviewed_week(started_at)
    meeting_week = current_week(started_at)
    return {
        m.id: measurable_status(m.goal, scores.get((m.id, week)), week, meeting_week) for m in measurables
    }


def meeting_summary(
    mt: MeetingRow,
    measurables: Sequence[MeasurableRow],
    scores: Mapping[tuple[str, date], Decimal],
    issues: Sequence[IssueRow],
    todos: Sequence[TodoRow],
) -> JSONDict:
    """The report's block for one ended meeting (and the core of the API's Summary)."""
    return {
        "scorecard_week": reviewed_week(mt.started_at).isoformat(),
        "measurable_status": reviewed_statuses(mt.started_at, measurables, scores),
        "issues_solved": solved_during(issues, mt.id, mt.started_at, mt.ended_at),
        "todos_created": created_during(todos, mt.id, mt.started_at, mt.ended_at),
        "attendee_ids": sorted(mt.attendee_ids),
        "rating": rating_json(meeting_rating(mt.ratings)),
    }
