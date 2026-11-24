"""Role invariants in the database (brief 2.7: "database constraints reject invalid data, not only the app").

- A rating belongs to an attendee: composite FK meeting_ratings(meeting_id, user_id) ->
  meeting_attendees(meeting_id, user_id) (MT-8, INT-10).
- Only someone who may write in the team (an Admin, or a Team Member of that team: AUTH-2..4, INT-6) can
  own a Measurable, Rock, Issue or To-Do, facilitate a meeting or rate one. These span tables (users,
  memberships, meetings), which a CHECK cannot read, so BEFORE INSERT/UPDATE triggers enforce them and
  raise check_violation (SQLSTATE 23514) naming the rule. They guard writes to the rows above; role and
  membership changes are out of scope (users and teams are seeded and never edited), so a later change
  there is not re-validated against existing rows.

Triggers are not part of the SQLAlchemy metadata, so `alembic check` does not compare them; DB-22 tests
them directly.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RATING_ATTENDEE_FK = "fk_meeting_ratings_meeting_id_user_id_meeting_attendees"

# (table, user column, how to find the row's team, trigger name)
GUARDED = (
    ("measurables", "owner_id", "NEW.team_id", "trg_measurables_owner_can_write"),
    ("rocks", "owner_id", "NEW.team_id", "trg_rocks_owner_can_write"),
    ("issues", "owner_id", "NEW.team_id", "trg_issues_owner_can_write"),
    ("todos", "owner_id", "NEW.team_id", "trg_todos_owner_can_write"),
    ("meetings", "facilitator_id", "NEW.team_id", "trg_meetings_facilitator_can_write"),
    (
        "meeting_ratings",
        "user_id",
        "(SELECT m.team_id FROM meetings m WHERE m.id = NEW.meeting_id)",
        "trg_meeting_ratings_rater_can_write",
    ),
)


def upgrade() -> None:
    op.create_foreign_key(
        RATING_ATTENDEE_FK,
        "meeting_ratings",
        "meeting_attendees",
        ["meeting_id", "user_id"],
        ["meeting_id", "user_id"],
    )
    # True when an existing user may NOT write in an existing team. A user or team that does not exist is
    # left to the foreign keys (which then raise foreign_key_violation, as before this migration).
    op.execute(
        """
        CREATE FUNCTION l10_may_not_write(p_user text, p_team text) RETURNS boolean
        LANGUAGE sql STABLE SET search_path = public, pg_temp AS $$
            SELECT EXISTS (SELECT 1 FROM users u WHERE u.id = p_user)
               AND EXISTS (SELECT 1 FROM teams t WHERE t.id = p_team)
               AND NOT EXISTS (
                   SELECT 1 FROM users u
                   WHERE u.id = p_user
                     AND (u.role = 'admin'
                          OR (u.role = 'team_member'
                              AND EXISTS (SELECT 1 FROM memberships m
                                          WHERE m.user_id = p_user AND m.team_id = p_team)))
               )
        $$
        """
    )
    for table, column, team_expr, trigger in GUARDED:
        function = f"{trigger}_fn"
        op.execute(
            f"""
            CREATE FUNCTION {function}() RETURNS trigger LANGUAGE plpgsql
            SET search_path = public, pg_temp AS $$
            BEGIN
                IF l10_may_not_write(NEW.{column}, {team_expr}) THEN
                    RAISE EXCEPTION '{table}.{column} % may not write in this team (only an Admin, or a '
                                    'Team Member of the team)', NEW.{column}
                        USING ERRCODE = 'check_violation', CONSTRAINT = '{trigger}';
                END IF;
                RETURN NEW;
            END
            $$
            """
        )
        op.execute(
            f"CREATE TRIGGER {trigger} BEFORE INSERT OR UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {function}()"
        )


def downgrade() -> None:
    for table, _column, _team, trigger in reversed(GUARDED):
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"DROP FUNCTION {trigger}_fn()")
    op.execute("DROP FUNCTION l10_may_not_write(text, text)")
    op.drop_constraint(RATING_ATTENDEE_FK, "meeting_ratings", type_="foreignkey")
