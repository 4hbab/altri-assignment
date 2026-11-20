"""Business rules RULE-1..RULE-7 as pure functions. RT-04..RT-19 and extras.

Contract: docs/contracts.md section 2, app/domain/rules.py. Every planted seed trap from
docs/requirements.md section 5 appears below as an explicit case with the seed's literal values.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app.domain.rules import (
    Completion,
    Goal,
    IssueFacts,
    MilestoneFacts,
    TodoFacts,
    is_overdue,
    issue_order,
    make_issue_title,
    measurable_status,
    meeting_rating,
    rock_progress,
    rock_status,
    todo_completion,
)
from app.domain.time import today

pytestmark = pytest.mark.unit

CURRENT = date(2026, 11, 9)  # current week at the default now
CLOSED = date(2026, 11, 2)  # last closed week
TODAY = date(2026, 11, 11)  # today at the default now


def utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def d(iso: str) -> date:
    return date.fromisoformat(iso)


def D(v: str | int) -> Decimal:
    return Decimal(str(v))


AT_LEAST_10 = Goal(type="at_least", value=D(10))
AT_MOST_3 = Goal(type="at_most", value=D("3.0"))
BETWEEN_2_4 = Goal(type="between", min=D(2), max=D(4))
EXACTLY_1 = Goal(type="exactly", value=D(1))
AT_LEAST_500 = Goal(type="at_least", value=D(500))


# ================================================================ RULE-1: measurable status


@pytest.mark.parametrize(
    ("goal", "score"),
    [
        (AT_LEAST_10, "10"),
        (AT_MOST_3, "3.0"),  # m2 Nov 2 = 3.0
        (BETWEEN_2_4, "2"),  # min boundary
        (BETWEEN_2_4, "2.0"),  # m3 Oct 19 = 2.0
        (BETWEEN_2_4, "4"),  # m3 Aug 31 = 4
        (EXACTLY_1, "1"),
        (EXACTLY_1, "1.0"),  # numeric, not textual, equality
        (AT_LEAST_500, "500"),  # m5 Aug 31 = 500
    ],
    ids=[
        "at_least=value",
        "at_most=value",
        "between=min",
        "between=min-2.0",
        "between=max",
        "exactly=value",
        "exactly-1.0",
        "m5-500",
    ],
)
def test_RT_04_goal_boundaries_are_on_track(goal: Goal, score: str) -> None:
    assert measurable_status(goal, D(score), CLOSED, CURRENT) == "on_track"


@pytest.mark.parametrize(
    ("goal", "score", "expected"),
    [
        (AT_LEAST_10, "11", "on_track"),
        (AT_LEAST_10, "1000000", "on_track"),
        (AT_MOST_3, "0", "on_track"),
        (AT_MOST_3, "2.99", "on_track"),
        (BETWEEN_2_4, "3", "on_track"),
        (BETWEEN_2_4, "3.3", "on_track"),
    ],
)
def test_RT_04b_inside_the_goal_is_on_track(goal: Goal, score: str, expected: str) -> None:
    assert measurable_status(goal, D(score), CLOSED, CURRENT) == expected


@pytest.mark.parametrize(
    ("goal", "score", "expected"),
    [
        (Goal(type="between", min=D(5), max=D(5)), "5", "on_track"),  # min == max
        (Goal(type="between", min=D(5), max=D(5)), "4.99", "off_track"),
        (Goal(type="between", min=D(5), max=D(5)), "5.01", "off_track"),
        (Goal(type="at_most", value=D(0)), "-1", "on_track"),  # negative score
        (Goal(type="at_least", value=D(-5)), "-5", "on_track"),  # negative goal boundary
        (Goal(type="at_least", value=D(-5)), "-5.01", "off_track"),
        (Goal(type="between", min=D(-2), max=D("-0.5")), "-0.5", "on_track"),
        (Goal(type="between", min=D(-2), max=D("-0.5")), "-0.49", "off_track"),
        (Goal(type="exactly", value=D("0.1")), "0.10", "on_track"),  # decimal equality
        (Goal(type="exactly", value=D("0.1")), "0.11", "off_track"),
        (Goal(type="at_most", value=D("2.5")), "2.5000", "on_track"),
        (Goal(type="at_least", value=D("99.95")), "99.949", "off_track"),
    ],
    ids=[
        "between-min=max-hit",
        "between-min=max-below",
        "between-min=max-above",
        "negative-score",
        "negative-goal-boundary",
        "negative-goal-below",
        "negative-range-max",
        "negative-range-above",
        "decimal-exact",
        "decimal-not-exact",
        "trailing-zeros",
        "decimal-just-below",
    ],
)
def test_RT_04c_degenerate_negative_and_decimal_goals(goal: Goal, score: str, expected: str) -> None:
    assert measurable_status(goal, D(score), CLOSED, CURRENT) == expected


@pytest.mark.parametrize(
    ("goal", "score"),
    [
        (AT_LEAST_10, "9.99"),
        (AT_LEAST_10, "9"),  # m1 Oct 26 = 9
        (AT_MOST_3, "3.01"),
        (AT_MOST_3, "3.1"),  # m2 Oct 5 = 3.1
        (BETWEEN_2_4, "1.99"),
        (BETWEEN_2_4, "1.8"),  # m3 Sep 14
        (BETWEEN_2_4, "4.01"),
        (BETWEEN_2_4, "4.5"),  # m3 Nov 2
        (EXACTLY_1, "0.99"),
        (EXACTLY_1, "1.01"),
        (EXACTLY_1, "0"),  # m4 Oct 26 = 0
        (EXACTLY_1, "2"),  # m4 Sep 21 = 2
        (AT_LEAST_500, "495"),  # m5 Aug 24
    ],
    ids=[
        "at_least-0.01",
        "m1-9",
        "at_most+0.01",
        "m2-3.1",
        "between-min-0.01",
        "m3-1.8",
        "between-max+0.01",
        "m3-4.5",
        "exactly-0.01",
        "exactly+0.01",
        "m4-0",
        "m4-2",
        "m5-495",
    ],
)
def test_RT_05_just_outside_the_goal_is_off_track(goal: Goal, score: str) -> None:
    assert measurable_status(goal, D(score), CLOSED, CURRENT) == "off_track"


@pytest.mark.parametrize(
    ("score", "week", "expected"),
    [
        (None, CLOSED, "off_track"),  # closed week, no score (m5 Nov 2)
        (None, d("2026-10-19"), "off_track"),  # m5 Oct 19
        (None, d("2026-08-17"), "off_track"),  # oldest week of the window
        (None, CURRENT, "pending"),  # current week, no score (m1 Nov 9)
        ("520", CURRENT, "on_track"),  # m5 Nov 9 = 520: current week WITH a score is evaluated
        ("480", CURRENT, "off_track"),  # evaluated, and can be off track
    ],
    ids=["closed-none", "m5-oct19-none", "oldest-none", "current-none", "m5-current-520", "current-480"],
)
def test_RT_06_missing_and_current_week_scores(score: str | None, week: date, expected: str) -> None:
    value = None if score is None else D(score)
    assert measurable_status(AT_LEAST_500, value, week, CURRENT) == expected


@pytest.mark.parametrize("goal", [AT_LEAST_10, AT_MOST_3, BETWEEN_2_4, EXACTLY_1], ids=lambda g: g.type)
def test_RT_06b_missing_score_rule_is_the_same_for_every_goal_type(goal: Goal) -> None:
    assert measurable_status(goal, None, CLOSED, CURRENT) == "off_track"
    assert measurable_status(goal, None, CURRENT, CURRENT) == "pending"


def test_RT_06c_future_week_without_score_is_pending_and_with_score_is_evaluated() -> None:
    future = CURRENT + timedelta(days=7)
    assert measurable_status(AT_LEAST_10, None, future, CURRENT) == "pending"
    assert measurable_status(AT_LEAST_10, D(10), future, CURRENT) == "on_track"
    assert measurable_status(AT_LEAST_10, D(9), future, CURRENT) == "off_track"


def test_RT_06d_closed_and_current_are_relative_to_the_current_week_argument() -> None:
    # Week Nov 9 unscored: pending while it is current, off track once Nov 16 is current (2026-11-16T06:00Z).
    assert measurable_status(AT_LEAST_10, None, CURRENT, CURRENT) == "pending"
    assert measurable_status(AT_LEAST_10, None, CURRENT, d("2026-11-16")) == "off_track"


# ================================================================ RULE-2: To-Do completion

WEEK = d("2026-11-02")  # Mon Nov 2 .. Sun Nov 8 (CST)
WEEK_END_LAST_SECOND = "2026-11-09T05:59:59Z"  # Sun Nov 8 23:59:59 CST
NEXT_WEEK_FIRST_SECOND = "2026-11-09T06:00:00Z"  # Mon Nov 9 00:00:00 CST
MIDWEEK = "2026-11-04T18:00:00Z"


def todos(due: int, done: int, week: date = WEEK) -> list[TodoFacts]:
    """`due` To-Dos due on the week's Wednesday, the first `done` of them done mid-week."""
    wed = week + timedelta(days=2)
    done_at = utc(MIDWEEK) + (week - WEEK)
    return [
        TodoFacts(id=f"t{i:03d}", due_date=wed, done_at=done_at if i < done else None) for i in range(due)
    ]


def test_RT_07_exactly_90_percent_meets_target() -> None:
    result = todo_completion(todos(10, 9), WEEK)
    assert result == Completion(due=10, done=9, rate_percent=90, meets_target=True)
    assert result is not None
    assert type(result.rate_percent) is int and type(result.meets_target) is bool


@pytest.mark.parametrize(
    ("due", "done", "rate", "meets"),
    [
        (9, 8, 89, False),  # 88.9%
        (3, 2, 67, False),  # 66.67%
        (8, 1, 13, False),  # 12.5% -> 13
        (29, 26, 90, False),  # 89.66%: rounded percent says 90, exact ratio is below 0.9
    ],
    ids=["8of9", "2of3", "1of8", "26of29"],
)
def test_RT_08_rate_is_half_up_and_target_uses_exact_ratio(
    due: int, done: int, rate: int, meets: bool
) -> None:
    assert todo_completion(todos(due, done), WEEK) == Completion(
        due=due, done=done, rate_percent=rate, meets_target=meets
    )


@pytest.mark.parametrize(
    ("due", "done", "rate", "meets"),
    [
        (10, 10, 100, True),
        (20, 18, 90, True),  # exactly 0.9 again
        (1000, 899, 90, False),  # 89.9 -> 90 but below target
        (1000, 900, 90, True),
        (1000, 901, 90, True),
        (4, 3, 75, False),  # README example
        (1, 0, 0, False),
        (200, 1, 1, False),  # 0.5% -> 1
    ],
)
def test_RT_08b_more_ratios(due: int, done: int, rate: int, meets: bool) -> None:
    assert todo_completion(todos(due, done), WEEK) == Completion(
        due=due, done=done, rate_percent=rate, meets_target=meets
    )


@pytest.mark.parametrize(
    ("week", "due_date", "done_at", "counted"),
    [
        # CST week Nov 2 (ends Sun Nov 8 23:59:59 CST = 2026-11-09T05:59:59Z)
        (WEEK, "2026-11-06", WEEK_END_LAST_SECOND, True),
        (WEEK, "2026-11-06", NEXT_WEEK_FIRST_SECOND, False),
        (WEEK, "2026-11-06", "2026-11-09T05:59:00Z", True),  # t28: Sun 23:59 local
        (WEEK, "2026-11-08", "2026-11-09T06:01:00Z", False),  # t29: Mon 00:01 local
        # CDT week Oct 19 (ends Sun Oct 25 23:59:59 CDT = 2026-10-26T04:59:59Z); a fixed UTC-6 gets this wrong
        (d("2026-10-19"), "2026-10-23", "2026-10-26T04:59:59Z", True),
        (d("2026-10-19"), "2026-10-23", "2026-10-26T05:00:00Z", False),
        # DST week Oct 26 (ends Sun Nov 1 23:59:59 CST = 2026-11-02T05:59:59Z)
        (d("2026-10-26"), "2026-10-30", "2026-11-02T05:30:00Z", True),  # t11
        (d("2026-10-26"), "2026-10-30", "2026-11-02T05:59:59Z", True),
        (d("2026-10-26"), "2026-10-30", "2026-11-02T06:00:00Z", False),
        # long after the due week
        (WEEK, "2026-11-06", "2026-11-20T15:00:00Z", False),
    ],
    ids=[
        "cst-sun-235959",
        "cst-mon-000000",
        "t28",
        "t29",
        "cdt-sun-235959",
        "cdt-mon-000000",
        "t11-dst-night",
        "dst-week-last-second",
        "dst-week-next-monday",
        "much-later",
    ],
)
def test_RT_09_done_by_end_of_week_is_a_local_boundary(
    week: date, due_date: str, done_at: str, counted: bool
) -> None:
    result = todo_completion([TodoFacts(id="t1", due_date=d(due_date), done_at=utc(done_at))], week)
    assert result is not None
    assert (result.due, result.done) == (1, 1 if counted else 0)


def test_RT_09b_seed_week_nov2_is_exactly_90_percent() -> None:
    # The ten Leadership To-Dos due in week Nov 2 with their seeded done_at (t28 on time, t29 late).
    seed_week = [
        ("t12", "2026-11-01", None),  # due the Sunday before: not in this week
        ("t20", "2026-11-04", "2026-11-03T20:00:00Z"),
        ("t21", "2026-11-03", "2026-11-03T17:00:00Z"),
        ("t22", "2026-11-04", "2026-11-04T18:00:00Z"),
        ("t23", "2026-11-05", "2026-11-05T16:00:00Z"),
        ("t24", "2026-11-05", "2026-11-04T21:00:00Z"),
        ("t25", "2026-11-06", "2026-11-06T19:00:00Z"),
        ("t26", "2026-11-07", "2026-11-06T22:00:00Z"),
        ("t27", "2026-11-07", "2026-11-07T15:00:00Z"),
        ("t28", "2026-11-06", "2026-11-09T05:59:00Z"),
        ("t29", "2026-11-08", "2026-11-09T06:01:00Z"),
        ("t30", "2026-11-11", None),  # due the week after
        ("t31", "2026-11-10", None),
    ]
    facts = [
        TodoFacts(id=i, due_date=d(due), done_at=utc(done) if done else None) for i, due, done in seed_week
    ]
    # t20..t29 are due in week Nov 2; t12 (week Oct 26) and t30/t31 (week Nov 9) must be ignored
    nov2 = [f for f in facts if WEEK <= f.due_date <= WEEK + timedelta(days=6)]
    assert len(nov2) == 10
    assert todo_completion(facts, WEEK) == Completion(due=10, done=9, rate_percent=90, meets_target=True)


def test_RT_09c_tz_argument_moves_the_week_end() -> None:
    from zoneinfo import ZoneInfo

    t28 = [TodoFacts(id="t28", due_date=d("2026-11-06"), done_at=utc("2026-11-09T05:59:00Z"))]
    assert todo_completion(t28, WEEK).done == 1  # type: ignore[union-attr]
    assert todo_completion(t28, WEEK, tz=ZoneInfo("UTC")).done == 0  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("due_date", "done_at"),
    [
        ("2026-10-27", "2026-10-26T19:00:00Z"),  # t10: done the day before it was due
        ("2026-11-06", "2026-11-02T06:00:00Z"),  # done in the first second of the due week
        ("2026-11-06", "2026-10-15T15:00:00Z"),  # done weeks before the due week
    ],
    ids=["t10", "first-second-of-week", "weeks-early"],
)
def test_RT_10_done_before_its_due_week_is_counted(due_date: str, done_at: str) -> None:
    week = date.fromisoformat(due_date) - timedelta(days=date.fromisoformat(due_date).weekday())
    result = todo_completion([TodoFacts(id="t10", due_date=d(due_date), done_at=utc(done_at))], week)
    assert result == Completion(due=1, done=1, rate_percent=100, meets_target=True)


def test_RT_10b_seed_week_oct26_t10_t11_t12() -> None:
    facts = [
        TodoFacts(id="t10", due_date=d("2026-10-27"), done_at=utc("2026-10-26T19:00:00Z")),
        TodoFacts(id="t11", due_date=d("2026-10-30"), done_at=utc("2026-11-02T05:30:00Z")),
        TodoFacts(id="t12", due_date=d("2026-11-01"), done_at=None),
    ]
    assert todo_completion(facts, d("2026-10-26")) == Completion(
        due=3, done=2, rate_percent=67, meets_target=False
    )


def test_RT_11_week_with_nothing_due_is_none() -> None:
    assert todo_completion([], WEEK) is None
    elsewhere = [
        TodoFacts(id="a", due_date=d("2026-11-01"), done_at=None),  # Sunday before
        TodoFacts(id="b", due_date=d("2026-11-09"), done_at=None),  # Monday after
    ]
    assert todo_completion(elsewhere, WEEK) is None


def test_RT_11b_due_window_is_monday_through_sunday_inclusive() -> None:
    facts = [
        TodoFacts(id="sun-before", due_date=d("2026-11-01"), done_at=utc(MIDWEEK)),
        TodoFacts(id="mon", due_date=d("2026-11-02"), done_at=utc(MIDWEEK)),
        TodoFacts(id="sun", due_date=d("2026-11-08"), done_at=None),
        TodoFacts(id="mon-after", due_date=d("2026-11-09"), done_at=utc(MIDWEEK)),
    ]
    assert todo_completion(facts, WEEK) == Completion(due=2, done=1, rate_percent=50, meets_target=False)


def test_RT_11c_accepts_any_iterable() -> None:
    def gen() -> Iterator[TodoFacts]:
        yield from todos(10, 9)

    assert todo_completion(gen(), WEEK) == Completion(due=10, done=9, rate_percent=90, meets_target=True)


# ================================================================ RULE-3: overdue


@pytest.mark.parametrize(
    ("due_date", "done_at", "overdue"),
    [
        ("2026-11-10", None, True),  # due yesterday, not done (t31)
        ("2026-11-11", None, False),  # due today (t30)
        ("2026-11-12", None, False),  # due tomorrow
        ("2026-11-10", "2026-11-10T20:00:00Z", False),  # due yesterday and done
        ("2026-11-01", None, True),  # t12, long overdue
        ("2026-11-01", "2026-11-05T15:00:00Z", False),  # done late is still done
    ],
    ids=["yesterday", "today", "tomorrow", "yesterday-done", "t12", "done-late"],
)
def test_RT_12_overdue_is_not_done_and_due_before_today(
    due_date: str, done_at: str | None, overdue: bool
) -> None:
    assert is_overdue(d(due_date), utc(done_at) if done_at else None, TODAY) is overdue


@pytest.mark.parametrize(
    ("now", "overdue"),
    [
        ("2026-11-11T05:59:00Z", False),  # local Nov 10: due today
        ("2026-11-11T06:00:00Z", True),  # local Nov 11: due yesterday
    ],
)
def test_RT_13_today_comes_from_the_local_date_of_now(now: str, overdue: bool) -> None:
    assert is_overdue(d("2026-11-10"), None, today(utc(now))) is overdue


# ================================================================ RULE-4: rock status


def ms(due: str, done: bool) -> MilestoneFacts:
    return MilestoneFacts(due_date=d(due), done=done)


R1 = [ms("2026-10-15", True), ms("2026-11-11", False), ms("2026-12-01", False)]  # ms1..ms3
R2 = [
    ms("2026-10-10", True),
    ms("2026-11-10", False),
    ms("2026-11-20", False),
    ms("2026-11-27", False),
    ms("2026-12-04", False),
    ms("2026-12-08", False),
    ms("2026-12-15", False),
    ms("2026-12-20", False),
]


@pytest.mark.parametrize(
    ("milestones", "expected"),
    [
        ([ms("2026-11-10", False)], "off_track"),  # unfinished, due yesterday
        ([ms("2026-11-11", False)], "on_track"),  # unfinished, due today: not past due
        ([ms("2026-11-12", False)], "on_track"),
        ([ms("2026-11-10", True)], "on_track"),  # past due but done
        ([ms("2026-11-12", False), ms("2026-11-01", False)], "off_track"),  # any one is enough
    ],
    ids=["due-yesterday", "due-today", "due-tomorrow", "past-due-done", "any-past-due"],
)
def test_RT_14_unfinished_milestone_past_due_makes_rock_off_track(
    milestones: list[MilestoneFacts], expected: str
) -> None:
    assert rock_status("on_track", milestones, TODAY) == expected


def test_RT_14b_seed_r1_ms2_due_today_and_r2_ms5_past_due() -> None:
    assert rock_status("on_track", R1, TODAY) == "on_track"  # ms2 due today
    assert rock_status("on_track", R2, TODAY) == "off_track"  # ms5 due yesterday, seeded on_track
    # at 2026-11-11T05:59Z it is still Nov 10 locally, so ms5 is due today
    assert rock_status("on_track", R2, today(utc("2026-11-11T05:59:00Z"))) == "on_track"


@pytest.mark.parametrize(
    ("seeded", "milestones", "expected"),
    [
        ("complete", [ms("2026-11-01", False)], "complete"),  # complete wins over a past-due milestone
        ("off_track", [], "off_track"),  # no milestones: seeded status alone
        ("on_track", [], "on_track"),
        ("complete", [], "complete"),
        ("off_track", [ms("2026-10-01", True), ms("2026-12-01", False)], "off_track"),  # seeded off stays off
    ],
    ids=["complete-past-due", "off-none", "on-none", "complete-none", "off-healthy-milestones"],
)
def test_RT_15_seeded_status(seeded: str, milestones: list[MilestoneFacts], expected: str) -> None:
    assert rock_status(seeded, milestones, TODAY) == expected  # type: ignore[arg-type]


# ================================================================ RULE-5: rock progress


@pytest.mark.parametrize(
    ("status", "milestones", "expected"),
    [
        ("on_track", R1, 33),  # r1: 1/3
        ("off_track", R2, 13),  # r2: 1/8 = 12.5 -> 13
        ("on_track", [], 0),  # r5
        ("complete", [], 100),  # r3
    ],
    ids=["1of3", "1of8", "none-on-track", "none-complete"],
)
def test_RT_16_progress_is_done_over_total_half_up(
    status: str, milestones: list[MilestoneFacts], expected: int
) -> None:
    result = rock_progress(status, milestones)  # type: ignore[arg-type]
    assert type(result) is int
    assert result == expected


@pytest.mark.parametrize(
    ("status", "milestones", "expected"),
    [
        ("off_track", [], 0),  # r4
        ("complete", [ms("2026-10-01", True), ms("2026-12-01", False)], 50),  # INT-5: milestones decide
        ("on_track", [ms("2026-10-01", True), ms("2026-10-02", True), ms("2026-12-01", False)], 67),
        ("on_track", [ms("2026-10-01", True), ms("2026-10-02", True)], 100),
        ("on_track", [ms("2026-12-01", False)], 0),
    ],
    ids=["none-off-track", "complete-with-milestones-INT5", "2of3", "all-done", "none-done"],
)
def test_RT_16b_more_progress_cases(status: str, milestones: list[MilestoneFacts], expected: int) -> None:
    assert rock_progress(status, milestones) == expected  # type: ignore[arg-type]


# ================================================================ RULE-6: issue order


def issue(id_: str, priority: int | None, created: str) -> IssueFacts:
    return IssueFacts(id=id_, priority=priority, created_at=utc(created))


SEED_LEAD_UNSOLVED = [
    issue("i1", 5, "2026-10-20T14:00:00Z"),
    issue("i2", 5, "2026-10-14T16:00:00Z"),
    issue("i3", 3, "2026-10-05T15:00:00Z"),
    issue("i4", None, "2026-09-01T15:00:00Z"),  # oldest, but no priority: last
    issue("i5", 4, "2026-11-09T16:00:00Z"),
]


def test_RT_17_seed_issue_order() -> None:
    assert [i.id for i in issue_order(SEED_LEAD_UNSOLVED)] == ["i2", "i1", "i5", "i3", "i4"]


def test_RT_17b_priority_desc_then_oldest_then_null_last() -> None:
    issues = [
        issue("a", 1, "2026-01-01T00:00:00Z"),
        issue("b", None, "2025-01-01T00:00:00Z"),
        issue("c", 5, "2026-06-01T00:00:00Z"),
        issue("d", 3, "2026-03-01T00:00:00Z"),
        issue("e", 5, "2026-02-01T00:00:00Z"),
        issue("f", None, "2024-06-01T00:00:00Z"),
        issue("g", 2, "2026-01-01T00:00:00Z"),
        issue("h", 4, "2026-01-01T00:00:00Z"),
        issue("k", 3, "2026-02-01T00:00:00Z"),
    ]
    expected = ["e", "c", "h", "k", "d", "g", "a", "f", "b"]
    for seed in range(5):
        shuffled = issues[:]
        random.Random(seed).shuffle(shuffled)
        assert [i.id for i in issue_order(shuffled)] == expected


def test_RT_17c_returns_the_same_facts_and_accepts_any_iterable() -> None:
    result = issue_order(iter(SEED_LEAD_UNSOLVED))
    assert isinstance(result, list)
    assert sorted(result, key=lambda i: i.id) == sorted(SEED_LEAD_UNSOLVED, key=lambda i: i.id)


def test_RT_17d_age_compares_instants_not_wall_clock() -> None:
    from datetime import timezone

    # "x" was created at 10:00Z; "y" at 09:30Z written with a +02:00 offset (11:30 wall clock): y is older.
    x = IssueFacts(id="x", priority=3, created_at=utc("2026-10-01T10:00:00Z"))
    y = IssueFacts(
        id="y", priority=3, created_at=datetime(2026, 10, 1, 11, 30, tzinfo=timezone(timedelta(hours=2)))
    )
    assert [i.id for i in issue_order([x, y])] == ["y", "x"]


@pytest.mark.parametrize("priority", [5, 1, None], ids=["p5", "p1", "none"])
def test_RT_18_equal_priority_and_created_at_break_by_id(priority: int | None) -> None:
    same = "2026-10-20T14:00:00Z"
    issues = [issue("i_c", priority, same), issue("i_a", priority, same), issue("i_b", priority, same)]
    assert [i.id for i in issue_order(issues)] == ["i_a", "i_b", "i_c"]
    assert [i.id for i in issue_order(list(reversed(issues)))] == ["i_a", "i_b", "i_c"]


# ================================================================ RULE-7: meeting rating


@pytest.mark.parametrize(
    ("ratings", "expected"),
    [
        ([8, 9, 8, 8], "8.3"),  # mt2: 33/4 = 8.25 -> 8.3 (banker's gives 8.2)
        ([8, 9, 7], "8.0"),  # mt1: 24/3 = 8 -> "8.0"
        ([10], "10.0"),
        ([1, 2], "1.5"),
        ([1, 1, 2], "1.3"),  # 1.333
        ([2, 2, 1], "1.7"),  # 1.666
        ([10, 9, 9, 9], "9.3"),  # 9.25 -> 9.3
        ([1, 2, 2, 2], "1.8"),  # 1.75
    ],
    ids=["mt2-8.25", "mt1-8.0", "single", "1.5", "1.33", "1.67", "9.25", "1.75"],
)
def test_RT_19_rating_is_mean_to_one_decimal_half_up(ratings: list[int], expected: str) -> None:
    result = meeting_rating(ratings)
    assert isinstance(result, Decimal)
    assert result == Decimal(expected)
    assert str(result) == expected


def test_RT_19b_no_ratings_is_none() -> None:
    assert meeting_rating([]) is None
    assert meeting_rating(iter([])) is None


def test_RT_19c_mt1_raters_only_average_is_8_0() -> None:
    # Contract: meeting_rating() takes the submitted ratings only. mt1 has five attendees (u1..u5) and three
    # ratings (8, 9, 7) -> 8.0; averaging over attendees would give 24/5 = 4.8. That the app passes only
    # raters' values (excluding the Observer and silent attendees) is proven end to end by API-19
    # (average_is_half_up_and_excludes_non_raters) and API-20 (mt1 rating 8.0), not here.
    assert meeting_rating([8, 9, 7]) == Decimal("8.0")
    assert meeting_rating([8, 9, 7]) != Decimal("4.8")


# ================================================================ RULE-8 / SC-3: Make it an Issue title


@pytest.mark.parametrize(
    ("name", "week_start", "title"),
    [
        ("New deals closed", "2026-11-02", "New deals closed, week of Nov 2"),  # i5 (single-digit day)
        ("Payroll runs", "2026-10-26", "Payroll runs, week of Oct 26"),  # i6 (double-digit day)
        ("Qualified leads", "2026-11-02", "Qualified leads, week of Nov 2"),
        ("Avg first response", "2026-11-09", "Avg first response, week of Nov 9"),
        ("Late shipments", "2026-08-17", "Late shipments, week of Aug 17"),
        ("Cash on hand", "2026-09-07", "Cash on hand, week of Sep 7"),
        ("Cash on hand", "2027-01-04", "Cash on hand, week of Jan 4"),
        ("Cash on hand", "2026-06-01", "Cash on hand, week of Jun 1"),
    ],
    ids=["nov2", "oct26", "m6-nov2", "nov9", "aug17", "sep7", "jan4", "jun1"],
)
def test_API_05b_make_issue_title_seed_format(name: str, week_start: str, title: str) -> None:
    assert make_issue_title(name, d(week_start)) == title
