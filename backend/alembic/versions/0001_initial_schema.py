"""Initial schema: contracts.md section 3 (PLAT-6, DB-01..DB-21).

Enums are CHECK constraints (no Postgres enum types, so the downgrade leaves nothing behind).
The partial unique indexes back "one unsolved Issue per (measurable, week)" (RULE-8; the arbiter of
Make it an Issue's INSERT ... ON CONFLICT) and "one active meeting per team" (MT-1). Composite foreign keys
keep an Issue's source Measurable, a To-Do's source Issue and the meeting an Issue was solved in or a
To-Do created in, in the row's own team.

Revision ID: 0001
Revises:
Create Date: 2026-11-20
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_clock",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("base_instant", sa.DateTime(timezone=True), nullable=False),
        sa.Column("wall_anchor", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_app_clock_single_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_clock")),
    )
    op.create_table(
        "companies",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_companies")),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.CheckConstraint("role IN ('admin', 'team_member', 'observer')", name=op.f("ck_users_role")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_sessions_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
    )
    op.create_index(op.f("ix_sessions_user_id"), "sessions", ["user_id"], unique=False)
    op.create_table(
        "teams",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("company_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name=op.f("fk_teams_company_id_companies")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teams")),
    )
    op.create_table(
        "measurables",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Text(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("goal_type", sa.Text(), nullable=False),
        sa.Column("goal_value", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.Column("goal_min", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.Column("goal_max", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.CheckConstraint(
            "(goal_type IN ('at_least', 'at_most', 'exactly')"
            " AND goal_value IS NOT NULL AND goal_min IS NULL AND goal_max IS NULL)"
            " OR (goal_type = 'between'"
            " AND goal_value IS NULL AND goal_min IS NOT NULL AND goal_max IS NOT NULL"
            " AND goal_min <= goal_max)",
            name=op.f("ck_measurables_goal_shape"),
        ),
        sa.CheckConstraint(
            "goal_type IN ('at_least', 'at_most', 'between', 'exactly')",
            name=op.f("ck_measurables_goal_type"),
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name=op.f("fk_measurables_owner_id_users")),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"], name=op.f("fk_measurables_team_id_teams")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_measurables")),
        sa.UniqueConstraint("team_id", "id", name=op.f("uq_measurables_team_id_id")),
    )
    op.create_table(
        "meetings",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("facilitator_id", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("section", sa.Text(), nullable=False),
        sa.Column("section_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("links_recorded", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.CheckConstraint("section IN ('scorecard', 'ids', 'conclude')", name=op.f("ck_meetings_section")),
        sa.CheckConstraint("ended_at >= started_at", name=op.f("ck_meetings_ended_after_started")),
        sa.ForeignKeyConstraint(
            ["facilitator_id"], ["users.id"], name=op.f("fk_meetings_facilitator_id_users")
        ),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"], name=op.f("fk_meetings_team_id_teams")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_meetings")),
        sa.UniqueConstraint("team_id", "id", name=op.f("uq_meetings_team_id_id")),
    )
    op.create_index(
        op.f("ix_meetings_team_id_started_at"), "meetings", ["team_id", "started_at"], unique=False
    )
    op.create_index(
        "uq_meetings_one_active_per_team",
        "meetings",
        ["team_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_table(
        "memberships",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"], name=op.f("fk_memberships_team_id_teams")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_memberships_user_id_users")),
        sa.PrimaryKeyConstraint("user_id", "team_id", name=op.f("pk_memberships")),
    )
    op.create_index(op.f("ix_memberships_team_id"), "memberships", ["team_id"], unique=False)
    op.create_table(
        "rocks",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Text(), nullable=False),
        sa.Column("quarter", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.CheckConstraint("quarter ~ '^[0-9]{4}-Q[1-4]$'", name=op.f("ck_rocks_quarter_format")),
        sa.CheckConstraint("status IN ('on_track', 'off_track', 'complete')", name=op.f("ck_rocks_status")),
        sa.CheckConstraint("title ~ '[^[:space:]]'", name=op.f("ck_rocks_title_not_blank")),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name=op.f("fk_rocks_owner_id_users")),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"], name=op.f("fk_rocks_team_id_teams")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rocks")),
    )
    op.create_index(op.f("ix_rocks_team_id"), "rocks", ["team_id"], unique=False)
    op.create_table(
        "issues",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Text(), nullable=False),
        sa.Column("priority", sa.SmallInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("solved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("source_measurable_id", sa.Text(), nullable=True),
        sa.Column("source_week_start", sa.Date(), nullable=True),
        sa.Column("solved_in_meeting_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(solved_at IS NULL AND resolution_note IS NULL)"
            " OR (solved_at IS NOT NULL AND resolution_note IS NOT NULL"
            " AND resolution_note ~ '[^[:space:]]')",
            name=op.f("ck_issues_solved_with_note"),
        ),
        sa.CheckConstraint("title ~ '[^[:space:]]'", name=op.f("ck_issues_title_not_blank")),
        sa.CheckConstraint(
            "(source_measurable_id IS NULL) = (source_week_start IS NULL)",
            name=op.f("ck_issues_source_both_or_neither"),
        ),
        sa.CheckConstraint(
            "EXTRACT(ISODOW FROM source_week_start) = 1", name=op.f("ck_issues_source_week_monday")
        ),
        sa.CheckConstraint("priority BETWEEN 1 AND 5", name=op.f("ck_issues_priority_range")),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name=op.f("fk_issues_owner_id_users")),
        sa.ForeignKeyConstraint(
            ["team_id", "solved_in_meeting_id"],
            ["meetings.team_id", "meetings.id"],
            name=op.f("fk_issues_team_id_solved_in_meeting_id_meetings"),
        ),
        sa.ForeignKeyConstraint(
            ["team_id", "source_measurable_id"],
            ["measurables.team_id", "measurables.id"],
            name=op.f("fk_issues_team_id_source_measurable_id_measurables"),
        ),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"], name=op.f("fk_issues_team_id_teams")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_issues")),
        sa.UniqueConstraint("team_id", "id", name=op.f("uq_issues_team_id_id")),
    )
    op.create_index(
        "uq_issues_one_unsolved_per_source",
        "issues",
        ["source_measurable_id", "source_week_start"],
        unique=True,
        postgresql_where=sa.text("solved_at IS NULL"),
    )
    op.create_table(
        "meeting_attendees",
        sa.Column("meeting_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["meeting_id"], ["meetings.id"], name=op.f("fk_meeting_attendees_meeting_id_meetings")
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_meeting_attendees_user_id_users")),
        sa.PrimaryKeyConstraint("meeting_id", "user_id", name=op.f("pk_meeting_attendees")),
    )
    op.create_table(
        "meeting_ratings",
        sa.Column("meeting_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rating BETWEEN 1 AND 10", name=op.f("ck_meeting_ratings_rating_range")),
        sa.ForeignKeyConstraint(
            ["meeting_id"], ["meetings.id"], name=op.f("fk_meeting_ratings_meeting_id_meetings")
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_meeting_ratings_user_id_users")),
        sa.PrimaryKeyConstraint("meeting_id", "user_id", name=op.f("pk_meeting_ratings")),
    )
    op.create_table(
        "milestones",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("rock_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("done", sa.Boolean(), nullable=False),
        sa.CheckConstraint("title ~ '[^[:space:]]'", name=op.f("ck_milestones_title_not_blank")),
        sa.ForeignKeyConstraint(["rock_id"], ["rocks.id"], name=op.f("fk_milestones_rock_id_rocks")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_milestones")),
    )
    op.create_index(op.f("ix_milestones_rock_id"), "milestones", ["rock_id"], unique=False)
    op.create_table(
        "scores",
        sa.Column("measurable_id", sa.Text(), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(precision=16, scale=4), nullable=False),
        sa.CheckConstraint("EXTRACT(ISODOW FROM week_start) = 1", name=op.f("ck_scores_week_start_monday")),
        sa.ForeignKeyConstraint(
            ["measurable_id"], ["measurables.id"], name=op.f("fk_scores_measurable_id_measurables")
        ),
        sa.PrimaryKeyConstraint("measurable_id", "week_start", name=op.f("pk_scores")),
    )
    op.create_table(
        "todos",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Text(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_issue_id", sa.Text(), nullable=True),
        sa.Column("created_in_meeting_id", sa.Text(), nullable=True),
        sa.CheckConstraint("title ~ '[^[:space:]]'", name=op.f("ck_todos_title_not_blank")),
        sa.ForeignKeyConstraint(
            ["team_id", "created_in_meeting_id"],
            ["meetings.team_id", "meetings.id"],
            name=op.f("fk_todos_team_id_created_in_meeting_id_meetings"),
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name=op.f("fk_todos_owner_id_users")),
        sa.ForeignKeyConstraint(
            ["team_id", "source_issue_id"],
            ["issues.team_id", "issues.id"],
            name=op.f("fk_todos_team_id_source_issue_id_issues"),
        ),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"], name=op.f("fk_todos_team_id_teams")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_todos")),
    )
    op.create_index(op.f("ix_todos_team_id_due_date"), "todos", ["team_id", "due_date"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_todos_team_id_due_date"), table_name="todos")
    op.drop_table("todos")
    op.drop_table("scores")
    op.drop_index(op.f("ix_milestones_rock_id"), table_name="milestones")
    op.drop_table("milestones")
    op.drop_table("meeting_ratings")
    op.drop_table("meeting_attendees")
    op.drop_index(
        "uq_issues_one_unsolved_per_source",
        table_name="issues",
        postgresql_where=sa.text("solved_at IS NULL"),
    )
    op.drop_table("issues")
    op.drop_index(op.f("ix_rocks_team_id"), table_name="rocks")
    op.drop_table("rocks")
    op.drop_index(op.f("ix_memberships_team_id"), table_name="memberships")
    op.drop_table("memberships")
    op.drop_index(
        "uq_meetings_one_active_per_team", table_name="meetings", postgresql_where=sa.text("ended_at IS NULL")
    )
    op.drop_index(op.f("ix_meetings_team_id_started_at"), table_name="meetings")
    op.drop_table("meetings")
    op.drop_table("measurables")
    op.drop_table("teams")
    op.drop_index(op.f("ix_sessions_user_id"), table_name="sessions")
    op.drop_table("sessions")
    op.drop_table("users")
    op.drop_table("companies")
    op.drop_table("app_clock")
