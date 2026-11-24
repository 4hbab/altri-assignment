"""Computed values shared by the rules report and the API, so each rule lives once (CLAUDE.md).

- `completion_json`: one week's To-Do completion (RULE-2) in the report/API shape.
- `rating_json`: a meeting rating (RULE-7) as a JSON number with one decimal.
- `reviewed_week`: the Scorecard week a meeting reviews (INT-3).
- `solved_during` / `created_during`: the Issues solved and To-Dos created during a meeting (INT-1): the
  records linked to it by id. The app stores the link when it solves or creates inside a running meeting,
  and the seed stores it for the seeded meetings (from their [started_at, ended_at] windows).
- `meeting_summary`: the report's per-meeting block (starter README "meetings").

The inputs are the as-of-now rows from app/queries.py; nothing here touches the database or the clock.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol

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


class MeetingRef(Protocol):
    """What INT-1 needs of a meeting: MeetingRow (ended) or MeetingDetail (active or ended)."""

    @property
    def id(self) -> str: ...


def solved_during(issues: Iterable[IssueRow], mt: MeetingRef) -> list[str]:
    """INT-1: the team's Issues solved during meeting `mt` (linked to it). Sorted ids."""
    return sorted(i.id for i in issues if i.solved_at is not None and i.solved_in_meeting_id == mt.id)


def created_during(todos: Iterable[TodoRow], mt: MeetingRef) -> list[str]:
    """INT-1: the team's To-Dos created during meeting `mt` (linked to it). Sorted ids."""
    return sorted(t.id for t in todos if t.created_in_meeting_id == mt.id)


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
        "issues_solved": solved_during(issues, mt),
        "todos_created": created_during(todos, mt),
        "attendee_ids": sorted(mt.attendee_ids),
        "rating": rating_json(meeting_rating(mt.ratings)),
    }
