"""INT-1 in app/summaries.py: which Issues were solved and which To-Dos were created "during" a meeting.

- Every meeting counts ONLY the records whose stored `solved_in_meeting_id` / `created_in_meeting_id` is
  the meeting's id. A record timestamped inside its window but linked to another meeting (back-to-back
  meetings in the same second), or not linked at all (a write that lost the race with `end`), is not
  counted. The app stores the link while a meeting runs; the seed stores it for the seeded meetings from
  their closed [started_at, ended_at] windows (RT-23e, `app.seed._meeting_at`).

Pure: fact rows built by hand, no database.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.queries import IssueRow, MeetingRow, TodoRow
from app.seed import _meeting_at
from app.summaries import created_during, solved_during

pytestmark = pytest.mark.unit

START = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
END = START + timedelta(hours=1)
SECOND = timedelta(seconds=1)


def _meeting(ended_at: datetime | None = END) -> MeetingRow:
    return MeetingRow(
        id="mt_x",
        team_id="team_lead",
        started_at=START,
        ended_at=ended_at,  # type: ignore[arg-type]  # an active meeting has none (state view)
        attendee_ids=("u3",),
        ratings=(),
    )


def _issue(iid: str, solved_at: datetime | None, meeting: str | None) -> IssueRow:
    return IssueRow(
        id=iid,
        team_id="team_lead",
        priority=None,
        created_at=START - timedelta(days=3),
        solved_at=solved_at,
        solved_in_meeting_id=meeting,
    )


def _todo(tid: str, created_at: datetime, meeting: str | None) -> TodoRow:
    return TodoRow(
        id=tid,
        team_id="team_lead",
        due_date=date(2026, 11, 20),
        done_at=None,
        created_at=created_at,
        created_in_meeting_id=meeting,
    )


ISSUES = [
    _issue("i_linked", START + 10 * SECOND, "mt_x"),
    _issue("i_linked_late", END + timedelta(days=1), "mt_x"),  # linked, outside the window
    _issue("i_unlinked_in", START + 20 * SECOND, None),  # in the window, no link
    _issue("i_unlinked_at_start", START, None),
    _issue("i_unlinked_at_end", END, None),
    _issue("i_other", START, "mt_other"),  # in the window, linked to ANOTHER meeting
    _issue("i_unlinked_out", END + SECOND, None),
    _issue("i_open", None, None),  # not solved
]
TODOS = [
    _todo("t_linked", START + 10 * SECOND, "mt_x"),
    _todo("t_linked_late", END + timedelta(days=1), "mt_x"),
    _todo("t_unlinked_in", START + 20 * SECOND, None),
    _todo("t_unlinked_at_start", START, None),
    _todo("t_unlinked_at_end", END, None),
    _todo("t_other", END, "mt_other"),
    _todo("t_unlinked_before", START - SECOND, None),
]


def test_RT_23d_only_records_linked_to_the_meeting_count() -> None:
    mt = _meeting()
    assert solved_during(ISSUES, mt) == ["i_linked", "i_linked_late"]
    assert created_during(TODOS, mt) == ["t_linked", "t_linked_late"]


def test_RT_23d_an_active_meeting_counts_its_links_too() -> None:
    mt = _meeting(ended_at=None)
    assert solved_during(ISSUES, mt) == ["i_linked", "i_linked_late"]
    assert created_during(TODOS, mt) == ["t_linked", "t_linked_late"]


def _seed_meeting(mid: str, team: str, start: str, end: str | None) -> dict[str, object]:
    return {"id": mid, "team_id": team, "started_at": start, "ended_at": end}


def test_RT_23e_seed_links_records_inside_a_seeded_meetings_closed_window() -> None:
    """The seed turns seed.json's timestamps into links: [started_at, ended_at], both ends included, same
    team only, ended meetings only."""
    seed = {
        "meetings": [
            _seed_meeting("mt_a", "team_lead", "2026-11-09T15:00:00Z", "2026-11-09T16:00:00Z"),
            _seed_meeting("mt_open", "team_lead", "2026-11-10T15:00:00Z", None),
        ]
    }

    def at(ts: str | None, team: str = "team_lead") -> str | None:
        return _meeting_at(seed, team, None if ts is None else datetime.fromisoformat(ts))

    assert at("2026-11-09T15:00:00+00:00") == "mt_a"  # exactly at the start
    assert at("2026-11-09T16:00:00+00:00") == "mt_a"  # exactly at the end
    assert at("2026-11-09T14:59:59+00:00") is None
    assert at("2026-11-09T16:00:01+00:00") is None
    assert at("2026-11-09T15:30:00+00:00", team="team_sales") is None  # another team's meeting
    assert at("2026-11-10T15:30:00+00:00") is None  # a meeting that has not ended links nothing
    assert at(None) is None
