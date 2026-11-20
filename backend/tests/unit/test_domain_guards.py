"""Input guards of the pure rule functions (docs/contracts.md section 2).

The seed stores numbers as JSON floats (goal m2 is 3.0), so the boundary between the loaders and the rules
must reject floats rather than compare them inexactly. These cases make each guard load-bearing: deleting
or loosening one turns a test red.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.domain.rounding import percent, round_ratio_half_up
from app.domain.rules import (
    Goal,
    IssueFacts,
    MilestoneFacts,
    TodoFacts,
    issue_order,
    make_issue_title,
    measurable_status,
    meeting_rating,
    rock_progress,
    rock_status,
    todo_completion,
)

MONDAY = date(2026, 11, 2)
CURRENT = date(2026, 11, 9)
T = datetime(2026, 11, 11, 15, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"type": "at_most", "value": 3.0},
        {"type": "between", "min": 2.0, "max": Decimal(4)},
        {"type": "between", "min": Decimal(2), "max": 4.0},
    ],
)
def test_RT_04d_goal_rejects_float_numbers(kwargs: dict[str, object]) -> None:
    """A float goal would make the boundary comparison inexact (seed m2 is the JSON float 3.0)."""
    with pytest.raises(TypeError):
        Goal(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"type": "between", "min": Decimal(5), "max": Decimal(4)},  # min > max
        {"type": "between", "min": Decimal(2), "max": Decimal(4), "value": Decimal(3)},
        {"type": "between", "min": Decimal(2)},  # max missing
        {"type": "at_least"},  # value missing
        {"type": "exactly", "value": Decimal(1), "min": Decimal(0)},
        {"type": "roughly", "value": Decimal(1)},  # unknown goal type
    ],
)
def test_RT_04d_goal_rejects_malformed_shapes(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        Goal(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize("score", [3.0, True, "3"])
def test_RT_04d_score_must_be_decimal_or_int(score: object) -> None:
    goal = Goal(type="at_most", value=Decimal(3))
    with pytest.raises(TypeError):
        measurable_status(goal, score, MONDAY, CURRENT)  # type: ignore[arg-type]


def test_RT_04d_int_and_decimal_scores_compare_numerically() -> None:
    """Positive control: the guard accepts what the loaders produce (Decimal from numeric, int)."""
    goal = Goal(type="at_most", value=Decimal("3.0"))
    assert measurable_status(goal, 3, MONDAY, CURRENT) == "on_track"  # type: ignore[arg-type]
    assert measurable_status(goal, Decimal("3.0000"), MONDAY, CURRENT) == "on_track"


@pytest.mark.parametrize("ratings", [[0], [11], [8, 0], [True], [8.5]])
def test_RT_19d_meeting_rating_rejects_out_of_range_or_non_int(ratings: list[object]) -> None:
    with pytest.raises(ValueError):
        meeting_rating(ratings)  # type: ignore[arg-type]


@pytest.mark.parametrize("priority", [0, 6, True])
def test_RT_17e_issue_order_rejects_priority_outside_1_to_5(priority: object) -> None:
    issues = [IssueFacts(id="i1", priority=priority, created_at=T)]  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        issue_order(issues)


def test_RT_17e_issue_order_rejects_naive_created_at() -> None:
    issues = [IssueFacts(id="i1", priority=None, created_at=datetime(2026, 11, 11, 9, 0))]
    with pytest.raises(ValueError):
        issue_order(issues)


def test_RT_15b_rock_rules_reject_unknown_status() -> None:
    milestones = [MilestoneFacts(due_date=date(2026, 12, 1), done=False)]
    with pytest.raises(ValueError):
        rock_status("stalled", milestones, date(2026, 11, 11))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        rock_progress("stalled", milestones)  # type: ignore[arg-type]


def test_RT_11d_todo_completion_requires_a_monday_date() -> None:
    todos = [TodoFacts(id="t1", due_date=date(2026, 11, 4), done_at=None)]
    with pytest.raises(ValueError):
        todo_completion(todos, date(2026, 11, 3))  # a Tuesday
    with pytest.raises(TypeError):
        todo_completion(todos, datetime(2026, 11, 2, tzinfo=UTC))  # a datetime, not a date


def test_API_05c_make_issue_title_requires_a_monday_date() -> None:
    with pytest.raises(ValueError):
        make_issue_title("New deals closed", date(2026, 11, 3))
    with pytest.raises(TypeError):
        make_issue_title("New deals closed", datetime(2026, 11, 2, tzinfo=UTC))


def test_RT_20g_ratio_rounding_is_exact_beyond_28_digits() -> None:
    """Half-up on the exact ratio, at any magnitude (no 28-digit Decimal context rounding)."""
    assert percent(10**40, 3) == int("3" * 42)  # 100 * 10**40 / 3, a 42-digit whole percent
    assert round_ratio_half_up(10**40 + 1, 2, 1) == Decimal(f"{5 * 10**39}.5")
