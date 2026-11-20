"""Week, day and quarter math in company time (docs/requirements.md section 2).

Every conversion goes through `zoneinfo`; there is no fixed UTC offset anywhere (DST ends 2026-11-01,
so local Monday 00:00 is 05:00Z before and 06:00Z after). Instants must be timezone-aware: a naive
datetime has no defined instant, so every function that takes one raises ValueError.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from datetime import time as clock_time
from zoneinfo import ZoneInfo

COMPANY_TZ: ZoneInfo = ZoneInfo("America/Chicago")

_ONE_WEEK = timedelta(days=7)


def require_aware(instant: datetime, name: str = "instant") -> None:
    """A timezone-aware datetime, else TypeError (not a datetime) or ValueError (naive)."""
    if not isinstance(instant, datetime):
        raise TypeError(f"{name}: expected a datetime, got {type(instant).__name__}")
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError(f"{name}: naive datetime; an instant must carry a timezone")


def require_date(d: date, name: str = "date") -> None:
    """A plain date, else TypeError. datetime is a subclass of date; accepting one here would
    silently drop its time and zone."""
    if not isinstance(d, date) or isinstance(d, datetime):
        raise TypeError(f"{name}: expected a date, got {type(d).__name__}")


def local_date(instant: datetime, tz: ZoneInfo = COMPANY_TZ) -> date:
    """The calendar date of `instant` in `tz`."""
    require_aware(instant)
    return instant.astimezone(tz).date()


def today(now: datetime, tz: ZoneInfo = COMPANY_TZ) -> date:
    """Today in company time: the local date of `now`."""
    return local_date(now, tz)


def week_start_of(d: date) -> date:
    """The Monday of the week containing `d`."""
    require_date(d)
    return d - timedelta(days=d.weekday())


def week_of(instant: datetime, tz: ZoneInfo = COMPANY_TZ) -> date:
    """The week (named by its Monday) that contains `instant` in local time."""
    return week_start_of(local_date(instant, tz))


def _local_midnight_utc(d: date, tz: ZoneInfo) -> datetime:
    # Midnight is never skipped or repeated in America/Chicago (transitions happen at 02:00), so
    # fold=0 is exact; zoneinfo resolves the offset that applies on that particular date.
    return datetime.combine(d, clock_time(0), tzinfo=tz).astimezone(UTC)


def week_bounds(week_start: date, tz: ZoneInfo = COMPANY_TZ) -> tuple[datetime, datetime]:
    """UTC-aware half-open bounds [start, end) of the local week that starts on `week_start`.

    The span is 168 hours except across a DST change (169 in the week it ends, 167 when it starts).
    """
    require_date(week_start)
    if week_start.weekday() != 0:
        raise ValueError(f"week_start must be a Monday, got {week_start.isoformat()}")
    return _local_midnight_utc(week_start, tz), _local_midnight_utc(week_start + _ONE_WEEK, tz)


def current_week(now: datetime, tz: ZoneInfo = COMPANY_TZ) -> date:
    """The week containing today."""
    return week_of(now, tz)


def last_closed_week(now: datetime, tz: ZoneInfo = COMPANY_TZ) -> date:
    """The full week before the current one."""
    return current_week(now, tz) - _ONE_WEEK


def scorecard_weeks(now: datetime, tz: ZoneInfo = COMPANY_TZ, count: int = 13) -> list[date]:
    """`count` consecutive Mondays, ascending, ending with the current week."""
    if isinstance(count, bool) or not isinstance(count, int):
        raise TypeError("count must be an int")
    if count < 1:
        raise ValueError("count must be at least 1")
    last = current_week(now, tz)
    return [last - _ONE_WEEK * (count - 1 - i) for i in range(count)]


def quarter_of(d: date) -> str:
    """Calendar quarter label, e.g. "2026-Q4"."""
    require_date(d)
    return f"{d.year}-Q{(d.month - 1) // 3 + 1}"
