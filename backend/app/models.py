"""ORM models: the database schema of contracts.md section 3 (PLAT-6).

Every invariant the rules depend on is a database constraint, not only an application check:
enums are CHECK constraints, the "one unsolved Issue per (measurable, week)" and "one active meeting per
team" rules are partial unique indexes, and cross-team links are composite foreign keys.

The Alembic migrations create exactly this schema; `alembic check` (DB-21) proves they agree, so any change
here needs a migration in the same commit.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import get_args

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .domain.agenda import Section
from .domain.rules import GoalType, RockStatus

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

ROLES = ("admin", "team_member", "observer")
GOAL_TYPES: tuple[str, ...] = get_args(GoalType)
ROCK_STATUSES: tuple[str, ...] = get_args(RockStatus)
SECTIONS: tuple[str, ...] = get_args(Section)

TZ = DateTime(timezone=True)
SCORE = Numeric(16, 4)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


NON_BLANK = "~ '[^[:space:]]'"  # at least one non-whitespace character


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text)


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    company_id: Mapped[str] = mapped_column(Text, ForeignKey("companies.id"))
    name: Mapped[str] = mapped_column(Text)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email"),
        CheckConstraint(_in("role", ROLES), name="role"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        PrimaryKeyConstraint("user_id", "team_id"),
        Index(None, "team_id"),
    )

    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"))
    team_id: Mapped[str] = mapped_column(Text, ForeignKey("teams.id"))


class Measurable(Base):
    __tablename__ = "measurables"
    __table_args__ = (
        UniqueConstraint("team_id", "id"),
        CheckConstraint(_in("goal_type", GOAL_TYPES), name="goal_type"),
        CheckConstraint(
            "(goal_type IN ('at_least', 'at_most', 'exactly')"
            " AND goal_value IS NOT NULL AND goal_min IS NULL AND goal_max IS NULL)"
            " OR (goal_type = 'between'"
            " AND goal_value IS NULL AND goal_min IS NOT NULL AND goal_max IS NOT NULL"
            " AND goal_min <= goal_max)",
            name="goal_shape",
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    team_id: Mapped[str] = mapped_column(Text, ForeignKey("teams.id"))
    name: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"))
    unit: Mapped[str] = mapped_column(Text)
    goal_type: Mapped[str] = mapped_column(Text)
    goal_value: Mapped[Decimal | None] = mapped_column(SCORE)
    goal_min: Mapped[Decimal | None] = mapped_column(SCORE)
    goal_max: Mapped[Decimal | None] = mapped_column(SCORE)


class Score(Base):
    __tablename__ = "scores"
    __table_args__ = (
        PrimaryKeyConstraint("measurable_id", "week_start"),
        CheckConstraint("EXTRACT(ISODOW FROM week_start) = 1", name="week_start_monday"),
    )

    measurable_id: Mapped[str] = mapped_column(Text, ForeignKey("measurables.id"))
    week_start: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(SCORE)


class Rock(Base):
    __tablename__ = "rocks"
    __table_args__ = (
        CheckConstraint(_in("status", ROCK_STATUSES), name="status"),
        CheckConstraint("quarter ~ '^[0-9]{4}-Q[1-4]$'", name="quarter_format"),
        CheckConstraint(f"title {NON_BLANK}", name="title_not_blank"),
        Index(None, "team_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    team_id: Mapped[str] = mapped_column(Text, ForeignKey("teams.id"))
    title: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"))
    quarter: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)


class Milestone(Base):
    __tablename__ = "milestones"
    __table_args__ = (
        CheckConstraint(f"title {NON_BLANK}", name="title_not_blank"),
        Index(None, "rock_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    rock_id: Mapped[str] = mapped_column(Text, ForeignKey("rocks.id"))
    title: Mapped[str] = mapped_column(Text)
    due_date: Mapped[date] = mapped_column(Date)
    done: Mapped[bool] = mapped_column(Boolean)


class Meeting(Base):
    __tablename__ = "meetings"
    __table_args__ = (
        # Target of the (team_id, *_meeting_id) composite FKs on issues and todos.
        UniqueConstraint("team_id", "id"),
        CheckConstraint(_in("section", SECTIONS), name="section"),
        CheckConstraint("ended_at >= started_at", name="ended_after_started"),
        Index(
            "uq_meetings_one_active_per_team",
            "team_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
        Index(None, "team_id", "started_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    team_id: Mapped[str] = mapped_column(Text, ForeignKey("teams.id"))
    facilitator_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"))
    started_at: Mapped[datetime] = mapped_column(TZ)
    ended_at: Mapped[datetime | None] = mapped_column(TZ)
    section: Mapped[str] = mapped_column(Text)
    section_started_at: Mapped[datetime] = mapped_column(TZ)
    # INT-1: true for a meeting the app started, which stores its id on every Issue solved and To-Do
    # created in it; "during the meeting" then means exactly those records. False (the default) for rows
    # without recorded links (the seeded meetings), which use the [started_at, ended_at] window instead.
    links_recorded: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        UniqueConstraint("team_id", "id"),
        ForeignKeyConstraint(
            ["team_id", "source_measurable_id"],
            ["measurables.team_id", "measurables.id"],
        ),
        # The meeting an Issue was solved in belongs to the Issue's team (DB-10d).
        ForeignKeyConstraint(["team_id", "solved_in_meeting_id"], ["meetings.team_id", "meetings.id"]),
        CheckConstraint(f"title {NON_BLANK}", name="title_not_blank"),
        CheckConstraint("priority BETWEEN 1 AND 5", name="priority_range"),
        CheckConstraint(
            "(solved_at IS NULL AND resolution_note IS NULL)"
            f" OR (solved_at IS NOT NULL AND resolution_note IS NOT NULL AND resolution_note {NON_BLANK})",
            name="solved_with_note",
        ),
        CheckConstraint(
            "(source_measurable_id IS NULL) = (source_week_start IS NULL)", name="source_both_or_neither"
        ),
        CheckConstraint("EXTRACT(ISODOW FROM source_week_start) = 1", name="source_week_monday"),
        Index(
            "uq_issues_one_unsolved_per_source",
            "source_measurable_id",
            "source_week_start",
            unique=True,
            postgresql_where=text("solved_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    team_id: Mapped[str] = mapped_column(Text, ForeignKey("teams.id"))
    title: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"))
    priority: Mapped[int | None] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(TZ)
    solved_at: Mapped[datetime | None] = mapped_column(TZ)
    resolution_note: Mapped[str | None] = mapped_column(Text)
    source_measurable_id: Mapped[str | None] = mapped_column(Text)
    source_week_start: Mapped[date | None] = mapped_column(Date)
    solved_in_meeting_id: Mapped[str | None] = mapped_column(Text)


class Todo(Base):
    __tablename__ = "todos"
    __table_args__ = (
        ForeignKeyConstraint(["team_id", "source_issue_id"], ["issues.team_id", "issues.id"]),
        # The meeting a To-Do was created in belongs to the To-Do's team (DB-10d).
        ForeignKeyConstraint(["team_id", "created_in_meeting_id"], ["meetings.team_id", "meetings.id"]),
        CheckConstraint(f"title {NON_BLANK}", name="title_not_blank"),
        Index(None, "team_id", "due_date"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    team_id: Mapped[str] = mapped_column(Text, ForeignKey("teams.id"))
    title: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"))
    due_date: Mapped[date] = mapped_column(Date)
    done_at: Mapped[datetime | None] = mapped_column(TZ)
    created_at: Mapped[datetime] = mapped_column(TZ)
    source_issue_id: Mapped[str | None] = mapped_column(Text)
    created_in_meeting_id: Mapped[str | None] = mapped_column(Text)


class MeetingAttendee(Base):
    __tablename__ = "meeting_attendees"
    __table_args__ = (PrimaryKeyConstraint("meeting_id", "user_id"),)

    meeting_id: Mapped[str] = mapped_column(Text, ForeignKey("meetings.id"))
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"))
    joined_at: Mapped[datetime] = mapped_column(TZ)


class MeetingRating(Base):
    __tablename__ = "meeting_ratings"
    __table_args__ = (
        PrimaryKeyConstraint("meeting_id", "user_id"),
        CheckConstraint("rating BETWEEN 1 AND 10", name="rating_range"),
        # MT-8: only an attendee rates (migration 0002). The rater's role is checked by a trigger.
        ForeignKeyConstraint(
            ["meeting_id", "user_id"], ["meeting_attendees.meeting_id", "meeting_attendees.user_id"]
        ),
    )

    meeting_id: Mapped[str] = mapped_column(Text, ForeignKey("meetings.id"))
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"))
    rating: Mapped[int] = mapped_column(SmallInteger)
    updated_at: Mapped[datetime] = mapped_column(TZ)


class AppClock(Base):
    """INT-4: the single clock anchor row. now = base_instant + (wall - wall_anchor)."""

    __tablename__ = "app_clock"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    base_instant: Mapped[datetime] = mapped_column(TZ)
    wall_anchor: Mapped[datetime] = mapped_column(TZ)


class SessionRow(Base):
    """A server-side sign-in session. The `l10_session` cookie carries the id; sign-out sets revoked_at."""

    __tablename__ = "sessions"
    __table_args__ = (Index(None, "user_id"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(TZ)
    revoked_at: Mapped[datetime | None] = mapped_column(TZ)


# Every table name, parents first (the seed loads in this order).
TABLE_LOAD_ORDER = [
    "companies",
    "teams",
    "users",
    "memberships",
    "measurables",
    "scores",
    "rocks",
    "milestones",
    "meetings",
    "issues",
    "todos",
    "meeting_attendees",
    "meeting_ratings",
    "sessions",
    "app_clock",
]
