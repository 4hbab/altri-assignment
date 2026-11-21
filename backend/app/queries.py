"""Read a team's facts from the database as the inputs the pure rules take (app/domain/rules.py).

The rules report uses these today; the team-page and meeting APIs can reuse them, so a status, rate or order
is always computed from the same facts by the same function.

The loaders of timestamped records (To-Dos, Issues, meetings) take an aware `now` and apply the as-of-now
reading (INT-2):
- a To-Do or Issue whose `created_at` is after `now` does not exist yet (filtered in SQL);
- a `done_at` / `solved_at` after `now` has not happened yet, so the fact carries None;
- a meeting exists in a summary only once `ended_at <= now`.
Milestone `done` and scores carry no timestamp, so they are used as stored.

Values are converted to exactly what the domain functions accept: Decimal for numerics (never float),
UTC-aware datetimes, plain dates. The loaders only SELECT; the caller owns the connection and its transaction.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import Connection, select
from sqlalchemy.orm import aliased

from .domain.rules import Goal, GoalType, IssueFacts, MilestoneFacts, RockStatus, TodoFacts
from .domain.time import require_aware
from .models import (
    Issue,
    Measurable,
    Meeting,
    MeetingAttendee,
    MeetingRating,
    Milestone,
    Rock,
    Score,
    Team,
    Todo,
    User,
)

# ------------------------------------------------------------------------------------------ conversions


def utc(value: datetime) -> datetime:
    """A database timestamp as a UTC-aware datetime (naive values are refused, never guessed)."""
    require_aware(value, "timestamp")
    return value.astimezone(UTC)


def happened(value: datetime | None, now: datetime) -> bool:
    """INT-2: the timestamp exists and is not after `now`."""
    return value is not None and utc(value) <= now


def as_of(value: datetime | None, now: datetime) -> datetime | None:
    """The timestamp if it has happened by `now`, else None (e.g. a To-Do done after now is not done)."""
    return utc(value) if value is not None and happened(value, now) else None


def exact(value: object, what: str) -> Decimal:
    """A numeric column as Decimal. A float here would mean an inexact boundary comparison, so refuse it."""
    if isinstance(value, bool) or not isinstance(value, Decimal | int):
        raise TypeError(f"{what}: expected a Decimal from the database, got {type(value).__name__}")
    return value if isinstance(value, Decimal) else Decimal(value)


def goal_of(goal_type: str, value: object, low: object, high: object) -> Goal:
    """The `goal_*` columns of a measurable as a domain Goal (the DB check guarantees the shape)."""
    kind: GoalType
    if goal_type == "between":
        return Goal(type="between", min=exact(low, "goal_min"), max=exact(high, "goal_max"))
    if goal_type in ("at_least", "at_most", "exactly"):
        kind = goal_type  # type: ignore[assignment]  # narrowed by the membership test above
        return Goal(type=kind, value=exact(value, "goal_value"))
    raise ValueError(f"unknown goal type {goal_type!r}")


# ------------------------------------------------------------------------------------------ fact rows


@dataclass(frozen=True)
class MeasurableRow:
    id: str
    team_id: str
    goal: Goal


@dataclass(frozen=True)
class TodoRow:
    id: str
    team_id: str
    due_date: date
    done_at: datetime | None  # already as of now
    created_at: datetime
    created_in_meeting_id: str | None

    @property
    def facts(self) -> TodoFacts:
        return TodoFacts(id=self.id, due_date=self.due_date, done_at=self.done_at)


@dataclass(frozen=True)
class IssueRow:
    id: str
    team_id: str
    priority: int | None
    created_at: datetime
    solved_at: datetime | None  # already as of now
    solved_in_meeting_id: str | None

    @property
    def facts(self) -> IssueFacts:
        return IssueFacts(id=self.id, priority=self.priority, created_at=self.created_at)


@dataclass(frozen=True)
class RockRow:
    id: str
    team_id: str
    quarter: str
    status: RockStatus
    milestones: tuple[MilestoneFacts, ...]


@dataclass(frozen=True)
class MeetingRow:
    id: str
    team_id: str
    started_at: datetime
    ended_at: datetime
    attendee_ids: tuple[str, ...]
    ratings: tuple[int, ...]
    links_recorded: bool  # INT-1: count stored links (true) or the timestamp window (false)


# ------------------------------------------------------------------------------------------ loaders


def load_team_ids(conn: Connection) -> list[str]:
    """Every team id, sorted as plain strings."""
    return sorted(conn.execute(select(Team.id)).scalars())


def load_measurables(conn: Connection, team_ids: Collection[str]) -> list[MeasurableRow]:
    rows = conn.execute(
        select(
            Measurable.id,
            Measurable.team_id,
            Measurable.goal_type,
            Measurable.goal_value,
            Measurable.goal_min,
            Measurable.goal_max,
        )
        .where(Measurable.team_id.in_(sorted(team_ids)))
        .order_by(Measurable.id)
    )
    return [
        MeasurableRow(
            id=r.id, team_id=r.team_id, goal=goal_of(r.goal_type, r.goal_value, r.goal_min, r.goal_max)
        )
        for r in rows
    ]


def load_scores(
    conn: Connection, team_ids: Collection[str], weeks: Collection[date] | None = None
) -> dict[tuple[str, date], Decimal]:
    """(measurable_id, week_start) -> value for the given teams' measurables; only `weeks` when given."""
    stmt = (
        select(Score.measurable_id, Score.week_start, Score.value)
        .join(Measurable, Measurable.id == Score.measurable_id)
        .where(Measurable.team_id.in_(sorted(team_ids)))
    )
    if weeks is not None:
        stmt = stmt.where(Score.week_start.in_(sorted(weeks)))
    rows = conn.execute(stmt)
    return {(r.measurable_id, r.week_start): exact(r.value, "score") for r in rows}


def load_todos(conn: Connection, team_ids: Collection[str], now: datetime) -> list[TodoRow]:
    require_aware(now, "now")
    rows = conn.execute(
        select(
            Todo.id, Todo.team_id, Todo.due_date, Todo.done_at, Todo.created_at, Todo.created_in_meeting_id
        )
        .where(Todo.team_id.in_(sorted(team_ids)), Todo.created_at <= now)
        .order_by(Todo.id)
    )
    return [
        TodoRow(
            id=r.id,
            team_id=r.team_id,
            due_date=r.due_date,
            done_at=as_of(r.done_at, now),
            created_at=utc(r.created_at),
            created_in_meeting_id=r.created_in_meeting_id,
        )
        for r in rows
    ]


def load_issues(conn: Connection, team_ids: Collection[str], now: datetime) -> list[IssueRow]:
    require_aware(now, "now")
    rows = conn.execute(
        select(
            Issue.id,
            Issue.team_id,
            Issue.priority,
            Issue.created_at,
            Issue.solved_at,
            Issue.solved_in_meeting_id,
        )
        .where(Issue.team_id.in_(sorted(team_ids)), Issue.created_at <= now)
        .order_by(Issue.id)
    )
    return [
        IssueRow(
            id=r.id,
            team_id=r.team_id,
            priority=r.priority,
            created_at=utc(r.created_at),
            solved_at=as_of(r.solved_at, now),
            solved_in_meeting_id=r.solved_in_meeting_id,
        )
        for r in rows
    ]


def load_rocks(conn: Connection, team_ids: Collection[str], quarter: str | None = None) -> list[RockRow]:
    """Rocks with their Milestones; only `quarter`'s Rocks when one is given (INT-12)."""
    stmt = select(Rock.id, Rock.team_id, Rock.quarter, Rock.status).where(Rock.team_id.in_(sorted(team_ids)))
    if quarter is not None:
        stmt = stmt.where(Rock.quarter == quarter)
    rocks = conn.execute(stmt.order_by(Rock.id)).all()

    milestones: dict[str, list[MilestoneFacts]] = defaultdict(list)
    if rocks:
        for m in conn.execute(
            select(Milestone.rock_id, Milestone.due_date, Milestone.done)
            .where(Milestone.rock_id.in_([r.id for r in rocks]))
            .order_by(Milestone.due_date, Milestone.id)
        ):
            milestones[m.rock_id].append(MilestoneFacts(due_date=m.due_date, done=bool(m.done)))

    return [
        RockRow(
            id=r.id,
            team_id=r.team_id,
            quarter=r.quarter,
            status=r.status,
            milestones=tuple(milestones[r.id]),
        )
        for r in rocks
    ]


def load_ended_meetings(conn: Connection, team_ids: Collection[str], now: datetime) -> list[MeetingRow]:
    """Meetings that have ended by `now` (INT-2), with attendees and submitted ratings.

    Attendance and ratings are kept as stored: the API only accepts them while the meeting runs, so for a
    meeting that ended by `now` they all happened by `now` too.
    """
    require_aware(now, "now")
    meetings = conn.execute(
        select(Meeting.id, Meeting.team_id, Meeting.started_at, Meeting.ended_at, Meeting.links_recorded)
        .where(
            Meeting.team_id.in_(sorted(team_ids)),
            Meeting.ended_at.is_not(None),
            Meeting.ended_at <= now,
        )
        .order_by(Meeting.id)
    ).all()
    if not meetings:
        return []
    ids = [m.id for m in meetings]

    attendees: dict[str, list[str]] = defaultdict(list)
    for a in conn.execute(
        select(MeetingAttendee.meeting_id, MeetingAttendee.user_id).where(MeetingAttendee.meeting_id.in_(ids))
    ):
        attendees[a.meeting_id].append(a.user_id)

    ratings: dict[str, list[int]] = defaultdict(list)
    for r in conn.execute(
        select(MeetingRating.meeting_id, MeetingRating.rating).where(MeetingRating.meeting_id.in_(ids))
    ):
        ratings[r.meeting_id].append(int(r.rating))

    return [
        MeetingRow(
            id=m.id,
            team_id=m.team_id,
            started_at=utc(m.started_at),
            ended_at=utc(m.ended_at),
            attendee_ids=tuple(sorted(attendees[m.id])),
            ratings=tuple(ratings[m.id]),
            links_recorded=bool(m.links_recorded),
        )
        for m in meetings
    ]


# ------------------------------------------------------------------------------------------ team page details
#
# The Team page (and the meeting state) shows each record with its display fields (titles, owner names,
# source links) next to the facts the rules take. Each detail row carries the same fact row the report
# uses (`.row`), built by the same as-of-now reading, so statuses and orders are computed by the same
# domain functions from the same facts. One query per list, so the facts and the display fields come from
# one snapshot.


@dataclass(frozen=True)
class MeasurableDetail:
    row: MeasurableRow
    name: str
    unit: str
    owner_id: str
    owner_name: str


@dataclass(frozen=True)
class IssueDetail:
    row: IssueRow
    title: str
    owner_id: str
    owner_name: str
    resolution_note: str | None  # None unless solved as of now
    source_measurable_id: str | None
    source_measurable_name: str | None
    source_week_start: date | None


@dataclass(frozen=True)
class TodoDetail:
    row: TodoRow
    title: str
    owner_id: str
    owner_name: str
    source_issue_id: str | None
    source_issue_title: str | None


@dataclass(frozen=True)
class MilestoneDetail:
    id: str
    title: str
    due_date: date
    done: bool


@dataclass(frozen=True)
class RockDetail:
    row: RockRow
    title: str
    owner_id: str
    owner_name: str
    milestones: tuple[MilestoneDetail, ...]  # sorted by due_date, then id


def load_measurable_details(conn: Connection, team_id: str) -> list[MeasurableDetail]:
    """The team's Measurables with owner names, sorted by id."""
    rows = conn.execute(
        select(
            Measurable.id,
            Measurable.team_id,
            Measurable.name,
            Measurable.unit,
            Measurable.goal_type,
            Measurable.goal_value,
            Measurable.goal_min,
            Measurable.goal_max,
            User.id.label("owner_id"),
            User.name.label("owner_name"),
        )
        .join(User, User.id == Measurable.owner_id)
        .where(Measurable.team_id == team_id)
        .order_by(Measurable.id)
    )
    return [
        MeasurableDetail(
            row=MeasurableRow(
                id=r.id, team_id=r.team_id, goal=goal_of(r.goal_type, r.goal_value, r.goal_min, r.goal_max)
            ),
            name=r.name,
            unit=r.unit,
            owner_id=r.owner_id,
            owner_name=r.owner_name,
        )
        for r in rows
    ]


def load_issue_details(
    conn: Connection, team_id: str, now: datetime, ids: Collection[str] | None = None
) -> list[IssueDetail]:
    """The team's Issues as of `now` (INT-2), sorted by id: an Issue created after `now` does not exist
    and a `solved_at` after `now` reads as unsolved (note hidden too). With `ids`, exactly those Issues
    (the caller just wrote or looked them up), whatever their created_at."""
    require_aware(now, "now")
    source = aliased(Measurable)
    stmt = (
        select(
            Issue.id,
            Issue.team_id,
            Issue.title,
            Issue.priority,
            Issue.created_at,
            Issue.solved_at,
            Issue.resolution_note,
            Issue.solved_in_meeting_id,
            Issue.source_measurable_id,
            Issue.source_week_start,
            source.name.label("source_measurable_name"),
            User.id.label("owner_id"),
            User.name.label("owner_name"),
        )
        .join(User, User.id == Issue.owner_id)
        .outerjoin(source, source.id == Issue.source_measurable_id)
        .where(Issue.team_id == team_id)
        .order_by(Issue.id)
    )
    stmt = stmt.where(Issue.id.in_(sorted(ids))) if ids is not None else stmt.where(Issue.created_at <= now)
    out = []
    for r in conn.execute(stmt):
        solved_at = as_of(r.solved_at, now)
        out.append(
            IssueDetail(
                row=IssueRow(
                    id=r.id,
                    team_id=r.team_id,
                    priority=r.priority,
                    created_at=utc(r.created_at),
                    solved_at=solved_at,
                    solved_in_meeting_id=r.solved_in_meeting_id,
                ),
                title=r.title,
                owner_id=r.owner_id,
                owner_name=r.owner_name,
                resolution_note=r.resolution_note if solved_at is not None else None,
                source_measurable_id=r.source_measurable_id,
                source_measurable_name=r.source_measurable_name,
                source_week_start=r.source_week_start,
            )
        )
    return out


def load_todo_details(
    conn: Connection, team_id: str, now: datetime, ids: Collection[str] | None = None
) -> list[TodoDetail]:
    """The team's To-Dos as of `now` (INT-2), sorted by id: a To-Do created after `now` does not exist
    and a `done_at` after `now` reads as not done. With `ids`, exactly those To-Dos."""
    require_aware(now, "now")
    src = aliased(Issue)
    stmt = (
        select(
            Todo.id,
            Todo.team_id,
            Todo.title,
            Todo.due_date,
            Todo.done_at,
            Todo.created_at,
            Todo.created_in_meeting_id,
            Todo.source_issue_id,
            src.title.label("source_issue_title"),
            User.id.label("owner_id"),
            User.name.label("owner_name"),
        )
        .join(User, User.id == Todo.owner_id)
        .outerjoin(src, src.id == Todo.source_issue_id)
        .where(Todo.team_id == team_id)
        .order_by(Todo.id)
    )
    stmt = stmt.where(Todo.id.in_(sorted(ids))) if ids is not None else stmt.where(Todo.created_at <= now)
    return [
        TodoDetail(
            row=TodoRow(
                id=r.id,
                team_id=r.team_id,
                due_date=r.due_date,
                done_at=as_of(r.done_at, now),
                created_at=utc(r.created_at),
                created_in_meeting_id=r.created_in_meeting_id,
            ),
            title=r.title,
            owner_id=r.owner_id,
            owner_name=r.owner_name,
            source_issue_id=r.source_issue_id,
            source_issue_title=r.source_issue_title,
        )
        for r in conn.execute(stmt)
    ]


def load_rock_details(conn: Connection, team_id: str, quarter: str) -> list[RockDetail]:
    """The team's Rocks of `quarter` (INT-12) with owner names and Milestones, sorted by id."""
    rocks = conn.execute(
        select(
            Rock.id,
            Rock.team_id,
            Rock.title,
            Rock.quarter,
            Rock.status,
            User.id.label("owner_id"),
            User.name.label("owner_name"),
        )
        .join(User, User.id == Rock.owner_id)
        .where(Rock.team_id == team_id, Rock.quarter == quarter)
        .order_by(Rock.id)
    ).all()
    milestones: dict[str, list[MilestoneDetail]] = defaultdict(list)
    if rocks:
        for m in conn.execute(
            select(Milestone.id, Milestone.rock_id, Milestone.title, Milestone.due_date, Milestone.done)
            .where(Milestone.rock_id.in_([r.id for r in rocks]))
            .order_by(Milestone.due_date, Milestone.id)
        ):
            milestones[m.rock_id].append(
                MilestoneDetail(id=m.id, title=m.title, due_date=m.due_date, done=bool(m.done))
            )
    return [
        RockDetail(
            row=RockRow(
                id=r.id,
                team_id=r.team_id,
                quarter=r.quarter,
                status=r.status,
                milestones=tuple(MilestoneFacts(due_date=m.due_date, done=m.done) for m in milestones[r.id]),
            ),
            title=r.title,
            owner_id=r.owner_id,
            owner_name=r.owner_name,
            milestones=tuple(milestones[r.id]),
        )
        for r in rocks
    ]


# ------------------------------------------------------------------------------------------ meetings (live)
#
# The meeting page and its WebSocket show one meeting, active or ended, with names. The summary block
# itself (statuses, Issues solved, To-Dos created, rating) is computed by app/summaries.py from the same
# fact rows as the rules report.


@dataclass(frozen=True)
class MeetingDetail:
    id: str
    team_id: str
    facilitator_id: str
    facilitator_name: str
    started_at: datetime
    ended_at: datetime | None
    section: str
    section_started_at: datetime
    links_recorded: bool  # INT-1, see MeetingRow
    attendees: tuple[tuple[str, str, str], ...]  # (id, name, role), sorted by id
    ratings: tuple[tuple[str, int], ...]  # (user_id, rating), sorted by user_id

    @property
    def row(self) -> MeetingRow:
        """The fact row app/summaries.py takes. Only meaningful once the meeting has ended."""
        assert self.ended_at is not None, "a summary needs an ended meeting"
        return MeetingRow(
            id=self.id,
            team_id=self.team_id,
            started_at=self.started_at,
            ended_at=self.ended_at,
            attendee_ids=tuple(a[0] for a in self.attendees),
            ratings=tuple(r[1] for r in self.ratings),
            links_recorded=self.links_recorded,
        )


def load_active_meeting_id(conn: Connection, team_id: str) -> str | None:
    """The team's active meeting (at most one: partial unique index on meetings(team_id))."""
    return conn.execute(
        select(Meeting.id).where(Meeting.team_id == team_id, Meeting.ended_at.is_(None))
    ).scalar_one_or_none()


def load_meeting_detail(conn: Connection, team_id: str, meeting_id: str) -> MeetingDetail | None:
    """Meeting `meeting_id` of team `team_id` (None if there is no such meeting IN THAT TEAM), with its
    facilitator, attendees and ratings."""
    m = conn.execute(
        select(
            Meeting.id,
            Meeting.team_id,
            Meeting.started_at,
            Meeting.ended_at,
            Meeting.section,
            Meeting.section_started_at,
            Meeting.links_recorded,
            User.id.label("facilitator_id"),
            User.name.label("facilitator_name"),
        )
        .join(User, User.id == Meeting.facilitator_id)
        .where(Meeting.team_id == team_id, Meeting.id == meeting_id)
    ).one_or_none()
    if m is None:
        return None
    attendees = conn.execute(
        select(User.id, User.name, User.role)
        .join(MeetingAttendee, MeetingAttendee.user_id == User.id)
        .where(MeetingAttendee.meeting_id == m.id)
        .order_by(User.id)
    ).all()
    ratings = conn.execute(
        select(MeetingRating.user_id, MeetingRating.rating)
        .where(MeetingRating.meeting_id == m.id)
        .order_by(MeetingRating.user_id)
    ).all()
    return MeetingDetail(
        id=m.id,
        team_id=m.team_id,
        facilitator_id=m.facilitator_id,
        facilitator_name=m.facilitator_name,
        started_at=utc(m.started_at),
        ended_at=None if m.ended_at is None else utc(m.ended_at),
        section=m.section,
        section_started_at=utc(m.section_started_at),
        links_recorded=bool(m.links_recorded),
        # Sorted in Python, as plain strings: the database collation (e.g. en_US) may order differently.
        attendees=tuple(sorted((a.id, a.name, a.role) for a in attendees)),
        ratings=tuple(sorted((r.user_id, int(r.rating)) for r in ratings)),
    )
