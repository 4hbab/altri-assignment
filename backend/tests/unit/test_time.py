"""Week, day and quarter math in company time (America/Chicago). RT-01..RT-03 and extras.

Contract: docs/contracts.md section 2, app/domain/time.py. All inputs are explicit UTC literals so
that a fixed-offset implementation cannot pass by accident (DST ends 2026-11-01 and starts 2026-03-08).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.domain.time import (
    COMPANY_TZ,
    current_week,
    last_closed_week,
    local_date,
    quarter_of,
    scorecard_weeks,
    today,
    week_bounds,
    week_of,
    week_start_of,
)

pytestmark = pytest.mark.unit

SEED_NOW = "2026-11-11T15:00:00Z"


def utc(ts: str) -> datetime:
    """'2026-11-11T15:00:00Z' -> aware UTC datetime."""
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def d(iso: str) -> date:
    return date.fromisoformat(iso)


def mondays(first: str, last: str) -> list[date]:
    out, cur = [], d(first)
    while cur <= d(last):
        out.append(cur)
        cur += timedelta(days=7)
    return out


def test_RT_01f_company_tz_is_chicago() -> None:
    assert ZoneInfo("America/Chicago") == COMPANY_TZ


# ---------------------------------------------------------------- RT-01: week membership, both ends


@pytest.mark.parametrize(
    ("mon_0000_local", "sun_235959_local", "week"),
    [
        # CST week (after DST ended): Monday 00:00 local = 06:00Z
        ("2026-11-09T06:00:00Z", "2026-11-16T05:59:59Z", "2026-11-09"),
        ("2026-11-02T06:00:00Z", "2026-11-09T05:59:59Z", "2026-11-02"),
        # CDT week: Monday 00:00 local = 05:00Z
        ("2026-10-19T05:00:00Z", "2026-10-26T04:59:59Z", "2026-10-19"),
        # The 169-hour week in which DST ends: starts on CDT, ends on CST
        ("2026-10-26T05:00:00Z", "2026-11-02T05:59:59Z", "2026-10-26"),
        # The 167-hour week in which DST starts (2026-03-08): starts on CST, ends on CDT
        ("2026-03-02T06:00:00Z", "2026-03-09T04:59:59Z", "2026-03-02"),
    ],
    ids=["cst-nov9", "cst-nov2", "cdt-oct19", "dst-end-oct26", "dst-start-mar2"],
)
def test_RT_01_monday_0000_and_sunday_235959_local_are_the_same_week(
    mon_0000_local: str, sun_235959_local: str, week: str
) -> None:
    assert week_of(utc(mon_0000_local)) == d(week)
    assert week_of(utc(sun_235959_local)) == d(week)


@pytest.mark.parametrize(
    ("instant", "week"),
    [
        ("2026-11-09T05:59:59Z", "2026-11-02"),  # Sun Nov 8 23:59:59 CST: previous week
        ("2026-11-16T06:00:00Z", "2026-11-16"),  # Mon Nov 16 00:00 CST: next week
        ("2026-10-19T04:59:59Z", "2026-10-12"),  # Sun Oct 18 23:59:59 CDT
        ("2026-10-26T05:00:00Z", "2026-10-26"),
    ],
    ids=["just-before-nov9", "just-after-nov15", "just-before-oct19-cdt", "dst-week-start"],
)
def test_RT_01b_one_second_outside_the_week_belongs_to_the_neighbour(instant: str, week: str) -> None:
    assert week_of(utc(instant)) == d(week)


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        (datetime(2026, 11, 11, 1, 0, tzinfo=timezone(timedelta(hours=5))), "2026-11-10"),  # 20:00Z Nov 10
        (datetime(2026, 11, 11, 0, 30, tzinfo=timezone(timedelta(hours=-8))), "2026-11-11"),  # 08:30Z
        (datetime(2026, 11, 11, 3, 0, tzinfo=ZoneInfo("America/Chicago")), "2026-11-11"),
    ],
    ids=["plus5-offset", "minus8-offset", "already-chicago"],
)
def test_RT_01c_local_date_converts_any_aware_offset(instant: datetime, expected: str) -> None:
    assert local_date(instant) == d(expected)


@pytest.mark.parametrize("fn", [local_date, today, week_of, current_week], ids=lambda f: f.__name__)
def test_RT_01d_naive_datetime_is_rejected(fn) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        fn(datetime(2026, 11, 11, 15, 0, 0))


@pytest.mark.parametrize(
    ("day", "monday"),
    [
        ("2026-11-09", "2026-11-09"),  # Monday itself
        ("2026-11-10", "2026-11-09"),
        ("2026-11-11", "2026-11-09"),
        ("2026-11-14", "2026-11-09"),
        ("2026-11-15", "2026-11-09"),  # Sunday
        ("2026-11-01", "2026-10-26"),  # the DST Sunday
        ("2027-01-03", "2026-12-28"),  # across a year boundary
        ("2026-03-01", "2026-02-23"),  # across a month boundary
    ],
)
def test_RT_01e_week_start_of_returns_the_monday(day: str, monday: str) -> None:
    assert week_start_of(d(day)) == d(monday)


# ---------------------------------------------------------------- RT-02: the DST trap


@pytest.mark.parametrize(
    ("instant", "week"),
    [
        ("2026-11-02T05:30:00Z", "2026-10-26"),  # Sun Nov 1 23:30 CST (t11's done_at)
        ("2026-10-26T04:59:00Z", "2026-10-19"),  # Sun Oct 25 23:59 CDT
        ("2026-10-26T05:00:00Z", "2026-10-26"),  # Mon Oct 26 00:00 CDT; a fixed UTC-6 says Oct 19
    ],
    ids=["t11-sun-nov1-2330-cst", "sun-oct25-2359-cdt", "mon-oct26-0000-cdt"],
)
def test_RT_02_utc_instant_to_week_across_dst(instant: str, week: str) -> None:
    assert week_of(utc(instant)) == d(week)


@pytest.mark.parametrize(
    ("instant", "local"),
    [
        ("2026-11-02T05:30:00Z", "2026-11-01"),  # t11: still Sunday locally, Monday in UTC
        ("2026-11-09T05:59:00Z", "2026-11-08"),  # t28: Sunday 23:59 local
        ("2026-11-09T06:01:00Z", "2026-11-09"),  # t29: Monday 00:01 local
        ("2026-10-26T04:59:00Z", "2026-10-25"),
        ("2026-10-26T05:00:00Z", "2026-10-26"),
    ],
    ids=["t11", "t28", "t29", "cdt-sun", "cdt-mon"],
)
def test_RT_02b_local_date_of_seed_boundary_instants(instant: str, local: str) -> None:
    assert local_date(utc(instant)) == d(local)


@pytest.mark.parametrize(
    ("week_start", "start", "end", "hours"),
    [
        ("2026-11-09", "2026-11-09T06:00:00Z", "2026-11-16T06:00:00Z", 168),
        ("2026-10-19", "2026-10-19T05:00:00Z", "2026-10-26T05:00:00Z", 168),
        ("2026-10-26", "2026-10-26T05:00:00Z", "2026-11-02T06:00:00Z", 169),  # DST ends Nov 1
        ("2026-03-02", "2026-03-02T06:00:00Z", "2026-03-09T05:00:00Z", 167),  # DST starts Mar 8
    ],
    ids=["cst", "cdt", "dst-end-169h", "dst-start-167h"],
)
def test_RT_02c_week_bounds_are_local_midnights_in_utc(
    week_start: str, start: str, end: str, hours: int
) -> None:
    lo, hi = week_bounds(d(week_start))
    assert (lo, hi) == (utc(start), utc(end))
    assert lo.utcoffset() == timedelta(0) and hi.utcoffset() == timedelta(0), "bounds must be UTC-aware"
    assert hi - lo == timedelta(hours=hours)


@pytest.mark.parametrize("not_monday", ["2026-11-10", "2026-11-08", "2026-11-11", "2026-11-14"])
def test_RT_02d_week_bounds_rejects_non_monday(not_monday: str) -> None:
    with pytest.raises(ValueError):
        week_bounds(d(not_monday))


def test_RT_02e_week_bounds_contain_exactly_the_instants_week_of_maps_there() -> None:
    lo, hi = week_bounds(d("2026-10-26"))
    assert week_of(lo) == d("2026-10-26")
    assert week_of(hi - timedelta(seconds=1)) == d("2026-10-26")
    assert week_of(hi) == d("2026-11-02")
    assert week_of(lo - timedelta(seconds=1)) == d("2026-10-19")


# ---------------------------------------------------------------- RT-03: the 13-week window


@pytest.mark.parametrize(
    ("now", "first", "last"),
    [
        (SEED_NOW, "2026-08-17", "2026-11-09"),
        ("2026-11-16T06:00:00Z", "2026-08-24", "2026-11-16"),
        ("2026-11-16T05:59:59Z", "2026-08-17", "2026-11-09"),  # still Sunday Nov 15 locally
        ("2026-10-26T04:59:00Z", "2026-07-27", "2026-10-19"),  # CDT side
        ("2026-10-26T05:00:00Z", "2026-08-03", "2026-10-26"),
        ("2026-11-02T05:30:00Z", "2026-08-03", "2026-10-26"),  # DST night
        ("2027-01-04T15:00:00Z", "2026-10-12", "2027-01-04"),  # across the year boundary
    ],
    ids=["default", "nov16-0600z", "nov16-0559z", "oct26-0459z", "oct26-0500z", "dst-night", "next-year"],
)
def test_RT_03_scorecard_window_is_13_mondays_ending_with_current_week(
    now: str, first: str, last: str
) -> None:
    weeks = scorecard_weeks(utc(now))
    assert weeks == mondays(first, last)
    assert len(weeks) == 13
    assert all(w.weekday() == 0 for w in weeks)
    assert weeks[-1] == current_week(utc(now))


def test_RT_03b_window_crossing_dst_has_no_gaps_or_duplicates() -> None:
    weeks = scorecard_weeks(utc(SEED_NOW))  # Aug 17 (CDT) .. Nov 9 (CST)
    assert [b - a for a, b in zip(weeks, weeks[1:], strict=False)] == [timedelta(days=7)] * 12
    assert len(set(weeks)) == 13


def test_RT_03c_scorecard_weeks_honours_count() -> None:
    now = utc(SEED_NOW)
    assert scorecard_weeks(now, count=1) == [d("2026-11-09")]
    assert scorecard_weeks(now, count=3) == [d("2026-10-26"), d("2026-11-02"), d("2026-11-09")]


@pytest.mark.parametrize(
    ("now", "current", "closed"),
    [
        (SEED_NOW, "2026-11-09", "2026-11-02"),
        ("2026-11-16T05:59:59Z", "2026-11-09", "2026-11-02"),
        ("2026-11-16T06:00:00Z", "2026-11-16", "2026-11-09"),
        ("2026-10-26T04:59:00Z", "2026-10-19", "2026-10-12"),
        ("2026-10-26T05:00:00Z", "2026-10-26", "2026-10-19"),
        ("2026-11-02T05:30:00Z", "2026-10-26", "2026-10-19"),
        ("2026-11-02T06:00:00Z", "2026-11-02", "2026-10-26"),
    ],
)
def test_RT_03d_current_and_last_closed_week(now: str, current: str, closed: str) -> None:
    assert current_week(utc(now)) == d(current)
    assert last_closed_week(utc(now)) == d(closed)


@pytest.mark.parametrize(
    ("day", "quarter"),
    [
        ("2026-01-01", "2026-Q1"),
        ("2026-03-31", "2026-Q1"),
        ("2026-04-01", "2026-Q2"),
        ("2026-06-30", "2026-Q2"),
        ("2026-07-01", "2026-Q3"),
        ("2026-09-30", "2026-Q3"),
        ("2026-10-01", "2026-Q4"),
        ("2026-11-11", "2026-Q4"),
        ("2026-12-31", "2026-Q4"),
        ("2027-01-01", "2027-Q1"),
    ],
)
def test_RT_03e_quarter_of_calendar_boundaries(day: str, quarter: str) -> None:
    assert quarter_of(d(day)) == quarter


@pytest.mark.parametrize(
    ("now", "quarter"),
    [
        ("2027-01-01T05:59:59Z", "2026-Q4"),  # Dec 31 23:59:59 CST locally
        ("2027-01-01T06:00:00Z", "2027-Q1"),
        ("2026-10-01T04:59:59Z", "2026-Q3"),  # Sep 30 23:59:59 CDT locally
        ("2026-10-01T05:00:00Z", "2026-Q4"),
    ],
)
def test_RT_03f_quarter_of_today_uses_the_local_date(now: str, quarter: str) -> None:
    assert quarter_of(today(utc(now))) == quarter


# ---------------------------------------------------------------- "today" (used by RULE-3/RULE-4)


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (SEED_NOW, "2026-11-11"),
        ("2026-11-11T05:59:00Z", "2026-11-10"),  # RT-13: still Nov 10 in Chicago
        ("2026-11-11T06:00:00Z", "2026-11-11"),
        ("2026-10-26T04:59:00Z", "2026-10-25"),  # CDT: midnight is 05:00Z
        ("2026-10-26T05:00:00Z", "2026-10-26"),
    ],
)
def test_RT_13b_today_is_the_local_date_of_now(now: str, expected: str) -> None:
    assert today(utc(now)) == d(expected)
    assert today(utc(now)) == local_date(utc(now))


def test_RT_13c_explicit_tz_argument_is_honoured() -> None:
    # Same instant, different zone: shows the functions use their tz argument instead of a hard-coded zone.
    assert local_date(utc("2026-11-11T05:59:00Z"), ZoneInfo("UTC")) == d("2026-11-11")
    assert today(utc("2026-11-11T05:59:00Z"), ZoneInfo("UTC")) == d("2026-11-11")
    assert week_of(utc("2026-11-09T05:59:00Z"), ZoneInfo("UTC")) == d("2026-11-09")
    assert week_bounds(d("2026-11-09"), ZoneInfo("UTC")) == (
        utc("2026-11-09T00:00:00Z"),
        utc("2026-11-16T00:00:00Z"),
    )
