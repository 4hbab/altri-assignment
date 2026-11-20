"""Building blocks shared by the team-page write routes.

- `record_now(db)`: the application clock (INT-4) truncated to whole seconds, the value every stored record
  timestamp gets (contracts.md section 1).
- `new_id(prefix)`: a server-generated id that can never collide with a seed id (`i_<32 hex>`).
- `active_meeting_id(db, team_id)`: the team's active meeting, if any, so an Issue solved or a To-Do created
  while it runs is linked to it by id in the same transaction (INT-1). The row is locked FOR SHARE until
  the write commits, so the meeting cannot end in between: a linked record is always inside the meeting.
- `publish(request, team_id, resources, meeting_id=...)`: call AFTER `db.commit()`, never before. It sends
  `invalidate` for the touched resources and is the hook for the `meeting` message (contracts.md section 4,
  "Real-time"; API-49b): `meeting_id` names the active meeting whose `issues_solved` / `todos_created` the
  write changed. A refused write raises before committing, so it never reaches `publish`.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from ..broadcast import Broadcaster
from ..models import Meeting

Resource = Literal["scorecard", "issues", "todos", "rocks"]


def record_now(db: Session) -> datetime:
    return clock.truncate_to_seconds(clock.now(db))


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def active_meeting_id(db: Session, team_id: str) -> str | None:
    """The id of the team's active meeting (at most one: partial unique index), locked FOR SHARE."""
    stmt = (
        select(Meeting.id)
        .where(Meeting.team_id == team_id, Meeting.ended_at.is_(None))
        .with_for_update(read=True)
    )
    return db.execute(stmt).scalar_one_or_none()


def publish(
    request: Request, team_id: str, resources: Iterable[Resource], *, meeting_id: str | None = None
) -> None:
    """After a committed change in the team: tell every client of the team which lists to refetch."""
    broadcaster: Broadcaster = request.app.state.broadcaster
    broadcaster.invalidate(team_id, sorted(set(resources)))
    if meeting_id is not None:
        # Step 6 hook: the change altered the active meeting `meeting_id` (an Issue solved in it, a To-Do
        # created in it, or one of those records edited), so broadcast {"type":"meeting","meeting": state}
        # to the team here, after the commit, like every other message.
        pass
