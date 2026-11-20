"""Business rules RULE-1..RULE-7 and the SC-3 Issue title, as pure functions.

Contract: docs/contracts.md section 2. Callers pass facts already filtered "as of now" (INT-2) plus
the relevant `today`, `current_week` or `tz`; nothing here reads a clock or a database.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal, get_args
from zoneinfo import ZoneInfo

from app.domain.rounding import percent, round_ratio_half_up
from app.domain.time import COMPANY_TZ, local_date

Status = Literal["on_track", "off_track", "pending"]
RockStatus = Literal["on_track", "off_track", "complete"]
GoalType = Literal["at_least", "at_most", "between", "exactly"]

_GOAL_TYPES: frozenset[str] = frozenset(get_args(GoalType))
_ROCK_STATUSES: frozenset[str] = frozenset(get_args(RockStatus))

TODO_TARGET_NUMERATOR = 9  # RULE-2 target 90% = 9/10, compared as an exact ratio
TODO_TARGET_DENOMINATOR = 10

_MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _exact_number(name: str, value: object) -> Decimal:
    """Decimal or int only: floats would make boundary comparisons (3.0 vs 3) inexact."""
    if isinstance(value, bool) or not isinstance(value, Decimal | int):
        raise TypeError(f"{name} must be a Decimal or int, got {type(value).__name__}")
    number = value if isinstance(value, Decimal) else Decimal(value)
    if not number.is_finite():
        raise ValueError(f"{name} must be finite")
    return number


def _require_aware(name: str, instant: datetime) -> None:
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _require_monday(name: str, d: date) -> None:
    if d.weekday() != 0:
        raise ValueError(f"{name} must be a Monday, got {d.isoformat()}")


# ================================================================ RULE-1: measurable status


@dataclass(frozen=True)
class Goal:
    type: GoalType
    value: Decimal | None = None  # at_least / at_most / exactly
    min: Decimal | None = None  # between
    max: Decimal | None = None  # between

    def __post_init__(self) -> None:
        if self.type not in _GOAL_TYPES:
            raise ValueError(f"unknown goal type {self.type!r}")
        if self.type == "between":
            if self.min is None or self.max is None or self.value is not None:
                raise ValueError("a 'between' goal needs min and max and no value")
            if _exact_number("goal min", self.min) > _exact_number("goal max", self.max):
                raise ValueError("goal min must be <= max")
        else:
            if self.value is None or self.min is not None or self.max is not None:
                raise ValueError(f"an {self.type!r} goal needs a value and no min/max")
            _exact_number("goal value", self.value)


def _meets_goal(goal: Goal, score: Decimal) -> bool:
    # Boundaries are on track. Decimal comparison is numeric, so 3.0 == 3 and 0.10 == 0.1.
    if goal.type == "between":
        assert goal.min is not None and goal.max is not None
        return goal.min <= score <= goal.max
    assert goal.value is not None
    if goal.type == "at_least":
        return score >= goal.value
    if goal.type == "at_most":
        return score <= goal.value
    return score == goal.value


def measurable_status(goal: Goal, score: Decimal | None, week: date, current_week: date) -> Status:
    """RULE-1. Unscored: off track for a closed week, pending for the current (or a later) week.

    A score is always evaluated against the goal, whatever the week.
    """
    if score is None:
        return "off_track" if week < current_week else "pending"
    return "on_track" if _meets_goal(goal, _exact_number("score", score)) else "off_track"


# ================================================================ RULE-2 / RULE-3: To-Dos


@dataclass(frozen=True)
class TodoFacts:
    id: str
    due_date: date
    done_at: datetime | None  # UTC-aware; the caller has already applied as-of-now (INT-2)


@dataclass(frozen=True)
class Completion:
    due: int
    done: int
    rate_percent: int
    meets_target: bool  # exact ratio >= 0.9


def todo_completion(todos: Iterable[TodoFacts], week: date, tz: ZoneInfo = COMPANY_TZ) -> Completion | None:
    """RULE-2 for week W (a Monday): To-Dos due Mon..Sun of W, done if done by the end of W (local).

    A To-Do finished before its due week counts as done. Nothing due -> None. The target compares
    the exact ratio, so 26/29 (89.66%, shown as 90%) does not meet it.
    """
    _require_monday("week", week)
    sunday = week + timedelta(days=6)
    due = done = 0
    for todo in todos:
        if not week <= todo.due_date <= sunday:
            continue
        due += 1
        if todo.done_at is not None and local_date(todo.done_at, tz) <= sunday:
            done += 1
    if due == 0:
        return None
    return Completion(
        due=due,
        done=done,
        rate_percent=percent(done, due),
        meets_target=done * TODO_TARGET_DENOMINATOR >= due * TODO_TARGET_NUMERATOR,
    )


def is_overdue(due_date: date, done_at: datetime | None, today: date) -> bool:
    """RULE-3: not done and due before today. Due today is not overdue."""
    return done_at is None and due_date < today


# ================================================================ RULE-4 / RULE-5: Rocks


@dataclass(frozen=True)
class MilestoneFacts:
    due_date: date
    done: bool


def rock_status(seeded_status: RockStatus, milestones: Sequence[MilestoneFacts], today: date) -> RockStatus:
    """RULE-4: complete if seeded complete; off track if seeded off track or any unfinished Milestone
    is due before today (due today is not past due); otherwise on track."""
    if seeded_status not in _ROCK_STATUSES:
        raise ValueError(f"unknown rock status {seeded_status!r}")
    if seeded_status == "complete":
        return "complete"
    if seeded_status == "off_track":
        return "off_track"
    if any(not m.done and m.due_date < today for m in milestones):
        return "off_track"
    return "on_track"


def rock_progress(status: RockStatus, milestones: Sequence[MilestoneFacts]) -> int:
    """RULE-5: done / all Milestones as a whole percent, half up. No Milestones: 100 if complete,
    else 0. A complete Rock with Milestones still takes its progress from them (INT-5)."""
    if status not in _ROCK_STATUSES:
        raise ValueError(f"unknown rock status {status!r}")
    total = len(milestones)
    if total == 0:
        return 100 if status == "complete" else 0
    return percent(sum(1 for m in milestones if m.done), total)


# ================================================================ RULE-6: Issue order


@dataclass(frozen=True)
class IssueFacts:
    id: str
    priority: int | None
    created_at: datetime


def _issue_sort_key(issue: IssueFacts) -> tuple[bool, int, datetime, str]:
    _require_aware("created_at", issue.created_at)
    priority = issue.priority
    if priority is not None and (isinstance(priority, bool) or not 1 <= priority <= 5):
        raise ValueError(f"priority must be 1..5 or None, got {priority!r}")
    # Priority 5 -> 1, no priority last; then oldest first (aware datetimes compare as instants);
    # then id (INT-7).
    return (priority is None, -(priority or 0), issue.created_at, issue.id)


def issue_order(issues: Iterable[IssueFacts]) -> list[IssueFacts]:
    """RULE-6 with the INT-7 tie-break."""
    return sorted(issues, key=_issue_sort_key)


# ================================================================ RULE-7: meeting rating


def meeting_rating(ratings: Iterable[int]) -> Decimal | None:
    """RULE-7: mean of the submitted ratings, one decimal, half up (33/4 -> 8.3). None if empty."""
    values = list(ratings)
    for r in values:
        if isinstance(r, bool) or not isinstance(r, int) or not 1 <= r <= 10:
            raise ValueError(f"rating must be an int 1..10, got {r!r}")
    if not values:
        return None
    return round_ratio_half_up(sum(values), len(values), 1)


# ================================================================ SC-3: Make it an Issue title


def make_issue_title(measurable_name: str, week_start: date) -> str:
    """Seed format "<name>, week of <Mon D>", e.g. "New deals closed, week of Nov 2".

    The month abbreviation is spelled out here rather than taken from strftime("%b"), which depends
    on the process locale; the day has no zero padding.
    """
    _require_monday("week_start", week_start)
    return f"{measurable_name}, week of {_MONTH_ABBR[week_start.month - 1]} {week_start.day}"
