"""INT-1 in app/summaries.py: which Issues were solved and which To-Dos were created "during" a meeting.

- A meeting the app started (`links_recorded = true`) counts ONLY the records whose stored
  `solved_in_meeting_id` / `created_in_meeting_id` is the meeting's id. A record timestamped inside its
  window but linked to another meeting (back-to-back meetings in the same second), or not linked at all (a
  write that lost the race with `end`), is not counted.
- A meeting without recorded links (`links_recorded = false`: the seeded mt1/mt2) uses the timestamp
  window [started_at, ended_at] (closed), over records not linked to another meeting; a record linked to
  it by id still counts.

Pure: fact rows built by hand, no database.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.queries import IssueRow, MeetingRow, TodoRow
from app.summaries import created_during, solved_during

pytestmark = pytest.mark.unit

START = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
END = START + timedelta(hours=1)
SECOND = timedelta(seconds=1)


def _meeting(links_recorded: bool, ended_at: datetime | None = END) -> MeetingRow:
    return MeetingRow(
        id="mt_x",
        team_id="team_lead",
        started_at=START,
        ended_at=ended_at,  # type: ignore[arg-type]  # an active meeting has none (state view)
        attendee_ids=("u3",),
        ratings=(),
        links_recorded=links_recorded,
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


def test_RT_23d_recorded_links_count_only_records_linked_to_the_meeting() -> None:
    mt = _meeting(links_recorded=True)
    assert solved_during(ISSUES, mt) == ["i_linked", "i_linked_late"]
    assert created_during(TODOS, mt) == ["t_linked", "t_linked_late"]


def test_RT_23d_recorded_links_active_meeting_is_links_only() -> None:
    mt = _meeting(links_recorded=True, ended_at=None)
    assert solved_during(ISSUES, mt) == ["i_linked", "i_linked_late"]
    assert created_during(TODOS, mt) == ["t_linked", "t_linked_late"]


def test_RT_23d_without_recorded_links_the_closed_window_counts_unlinked_records() -> None:
    mt = _meeting(links_recorded=False)
    assert solved_during(ISSUES, mt) == [
        "i_linked",
        "i_linked_late",
        "i_unlinked_at_end",
        "i_unlinked_at_start",
        "i_unlinked_in",
    ]
    assert created_during(TODOS, mt) == [
        "t_linked",
        "t_linked_late",
        "t_unlinked_at_end",
        "t_unlinked_at_start",
        "t_unlinked_in",
    ]


def test_RT_23d_without_recorded_links_an_active_meeting_window_is_open_ended() -> None:
    mt = _meeting(links_recorded=False, ended_at=None)
    assert "i_unlinked_out" in solved_during(ISSUES, mt)
    assert "i_other" not in solved_during(ISSUES, mt)
    assert "t_unlinked_before" not in created_during(TODOS, mt)
