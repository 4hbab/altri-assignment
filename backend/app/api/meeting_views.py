"""Read models for meetings: MeetingState and Summary (contracts.md section 4, "Meetings"; MT-1, MT-5,
MT-8, MT-9, INT-1, INT-3, RULE-7).

Every computed value comes from the functions the rules report uses, so a meeting reads the same here, on
the WebSocket and in the report:
- Issues solved / To-Dos created during the meeting: app.summaries.solved_during / created_during (INT-1;
  an active meeting's window is open-ended), applied to the as-of-now fact rows of app/queries.py;
- the reviewed week and its statuses: app.summaries.reviewed_week / meeting_summary (INT-3, RULE-1);
- the average rating: app.domain.rules.meeting_rating, half up to one decimal (RULE-7).

The timer is derived, never stored: `section_elapsed_seconds` is the whole seconds between
`section_started_at` and the server clock (`now`, INT-4), or `ended_at` once the meeting has ended
(INT-18). `over_time` is elapsed > limit; the server never advances a section by itself (MT-5).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..clock import format_ts, format_ts_ms
from ..domain.rules import meeting_rating
from ..queries import (
    MeetingDetail,
    load_active_meeting_id,
    load_issue_details,
    load_issues,
    load_measurable_details,
    load_meeting_detail,
    load_scores,
    load_todo_details,
    load_todos,
)
from ..summaries import created_during, meeting_summary, rating_json, reviewed_week, solved_during
from . import views
from .schemas import (
    AgendaItemOut,
    AttendeeOut,
    MeetingStateOut,
    RatingOut,
    Section,
    SummaryIssueOut,
    SummaryMeasurableOut,
    SummaryOut,
    SummaryTodoOut,
    UserRef,
)

# MT-1: the agenda. Section order is the list order; NEXT_SECTION is what `advance` moves to.
AGENDA: tuple[tuple[Section, str, int], ...] = (
    ("scorecard", "Scorecard", 5),
    ("ids", "IDS", 60),
    ("conclude", "Conclude", 10),
)
SECTIONS: tuple[Section, ...] = tuple(s for s, _, _ in AGENDA)
SECTION_LIMIT_SECONDS: dict[str, int] = {s: minutes * 60 for s, _, minutes in AGENDA}
NEXT_SECTION: dict[str, Section] = {a: b for a, b in zip(SECTIONS, SECTIONS[1:], strict=False)}

_SECOND = timedelta(seconds=1)


def section_elapsed_seconds(d: MeetingDetail, now: datetime) -> int:
    """Whole seconds (floored) the current section has run, never negative; stopped at `ended_at`."""
    until = d.ended_at if d.ended_at is not None else now
    return max(0, (until - d.section_started_at) // _SECOND)


def state_from_detail(db: Session, d: MeetingDetail, now: datetime) -> MeetingStateOut:
    conn = db.connection()
    solved_ids = solved_during(load_issues(conn, [d.team_id], now), d.id, d.started_at, d.ended_at)
    created_ids = created_during(load_todos(conn, [d.team_id], now), d.id, d.started_at, d.ended_at)
    elapsed = section_elapsed_seconds(d, now)
    limit = SECTION_LIMIT_SECONDS[d.section]
    return MeetingStateOut(
        id=d.id,
        team_id=d.team_id,
        status="active" if d.ended_at is None else "ended",
        facilitator=UserRef(id=d.facilitator_id, name=d.facilitator_name),
        started_at=format_ts(d.started_at),
        ended_at=None if d.ended_at is None else format_ts(d.ended_at),
        section=d.section,  # type: ignore[arg-type]  # the DB check constraint limits it to SECTIONS
        section_started_at=format_ts(d.section_started_at),
        section_limit_seconds=limit,
        section_elapsed_seconds=elapsed,
        over_time=elapsed > limit,
        server_now=format_ts_ms(now),
        agenda=[AgendaItemOut(section=s, title=t, minutes=m) for s, t, m in AGENDA],
        attendees=[AttendeeOut(id=i, name=n, role=r) for i, n, r in d.attendees],  # type: ignore[arg-type]
        ratings=[RatingOut(user_id=u, rating=v) for u, v in d.ratings],
        average_rating=rating_json(meeting_rating(v for _, v in d.ratings)),
        scorecard_week=reviewed_week(d.started_at).isoformat(),
        issues_solved=views.issues_by_id(db, d.team_id, solved_ids, now) if solved_ids else [],
        todos_created=views.todos_by_id(db, d.team_id, created_ids, now) if created_ids else [],
    )


def meeting_state(db: Session, team_id: str, meeting_id: str, now: datetime) -> MeetingStateOut | None:
    """Meeting `meeting_id` of the team, or None if the team has no such meeting."""
    d = load_meeting_detail(db.connection(), team_id, meeting_id)
    return None if d is None else state_from_detail(db, d, now)


def active_meeting(db: Session, team_id: str, now: datetime) -> MeetingStateOut | None:
    meeting_id = load_active_meeting_id(db.connection(), team_id)
    return None if meeting_id is None else meeting_state(db, team_id, meeting_id, now)


def summary_from_detail(db: Session, d: MeetingDetail, now: datetime) -> SummaryOut:
    """MT-9 for an ended meeting: the rules report's block (app.summaries.meeting_summary) plus names."""
    assert d.ended_at is not None
    conn = db.connection()
    measurables = load_measurable_details(conn, d.team_id)
    scores = load_scores(conn, [d.team_id], [reviewed_week(d.started_at)])
    issues = load_issue_details(conn, d.team_id, now)
    todos = load_todo_details(conn, d.team_id, now)
    block = meeting_summary(
        d.row, [m.row for m in measurables], scores, [i.row for i in issues], [t.row for t in todos]
    )
    statuses: dict[str, str] = block["measurable_status"]
    issue_titles = {i.row.id: i.title for i in issues}
    todo_by_id = {t.row.id: t for t in todos}
    return SummaryOut(
        meeting_id=d.id,
        team_id=d.team_id,
        started_at=format_ts(d.started_at),
        ended_at=format_ts(d.ended_at),
        scorecard_week=block["scorecard_week"],
        measurable_status=statuses,  # type: ignore[arg-type]  # values come from measurable_status
        issues_solved=block["issues_solved"],
        todos_created=block["todos_created"],
        attendee_ids=block["attendee_ids"],
        rating=block["rating"],
        measurables=[
            SummaryMeasurableOut(id=m.row.id, name=m.name, status=statuses[m.row.id])  # type: ignore[arg-type]
            for m in sorted(measurables, key=lambda m: m.row.id)
        ],
        issues=[SummaryIssueOut(id=i, title=issue_titles[i]) for i in block["issues_solved"]],
        todos=[
            SummaryTodoOut(
                id=t,
                title=todo_by_id[t].title,
                owner=UserRef(id=todo_by_id[t].owner_id, name=todo_by_id[t].owner_name),
            )
            for t in block["todos_created"]
        ],
        attendees=[UserRef(id=i, name=n) for i, n, _ in d.attendees],
    )
