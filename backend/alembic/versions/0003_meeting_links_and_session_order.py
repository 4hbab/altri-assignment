"""One definition of "during the meeting"; sign-in order for sessions.

- INT-1: every meeting now means the records linked to it. Seeded meetings had no stored links and used
  their [started_at, ended_at] window (`meetings.links_recorded = false`); the seed now stores those links,
  and this migration backfills them for a database seeded before it, then drops `links_recorded`.
- `sessions.seq` (identity): the order of sign-ins, which `created_at` (whole seconds) cannot give, so the
  per-user session cap keeps exactly the newest ones.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-24
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Window -> links for meetings that relied on the window, exactly as summaries.py used to count them.
    op.execute(
        """
        UPDATE issues i SET solved_in_meeting_id = m.id
        FROM meetings m
        WHERE NOT m.links_recorded AND m.ended_at IS NOT NULL AND i.team_id = m.team_id
          AND i.solved_in_meeting_id IS NULL AND i.solved_at BETWEEN m.started_at AND m.ended_at
        """
    )
    op.execute(
        """
        UPDATE todos t SET created_in_meeting_id = m.id
        FROM meetings m
        WHERE NOT m.links_recorded AND m.ended_at IS NOT NULL AND t.team_id = m.team_id
          AND t.created_in_meeting_id IS NULL AND t.created_at BETWEEN m.started_at AND m.ended_at
        """
    )
    op.drop_column("meetings", "links_recorded")
    op.add_column(
        "sessions", sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False)
    )


def downgrade() -> None:
    op.drop_column("sessions", "seq")
    # Every meeting's records are linked now, which the old code reads as links_recorded = true.
    op.add_column(
        "meetings",
        sa.Column("links_recorded", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.execute("UPDATE meetings SET links_recorded = true")
