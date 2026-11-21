"""To-Dos and Rocks (TD-1..3, RK-1, RULE-2..5, INT-12, INT-16; contracts.md section 4, "To-Dos", "Rocks").

To-Dos are created from an Issue (app/api/issues.py). Here: the list with overdue flags and the last closed
week's completion, and done / undo. Rocks are read-only.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import StrictBool
from sqlalchemy import case, update

from .. import clock
from ..models import Todo
from . import views
from .body import RawBody, json_body, parse_body
from .deps import DB, TeamCtx, get_in_team, require_writer
from .schemas import RockOut, StrictBody, TodoOut, TodosOut, error_responses
from .writes import active_meeting_id, publish, record_now

router = APIRouter(prefix="/api/teams/{team_id}", tags=["todos", "rocks"])


class TodoDoneIn(StrictBody):
    """TD-3: `true` marks done at the server's now, `false` undoes. `done_at` itself is server-owned."""

    done: StrictBool


@router.get("/todos", summary="The team's To-Dos and completion", responses=error_responses(401, 404))
def list_todos(ctx: TeamCtx, db: DB) -> TodosOut:
    """Sorted by due date, then created_at, then id. `overdue`: not done and due before today (RULE-3).
    `completion`: the last closed week (RULE-2), null when nothing was due."""
    return views.todos(db, ctx.team_id, clock.now(db))


@router.patch(
    "/todos/{todo_id}",
    summary="Mark a To-Do done, or undo",
    openapi_extra=json_body(TodoDoneIn),
    responses=error_responses(401, 403, 404, 413, 415, 422),
)
def set_done(request: Request, ctx: TeamCtx, db: DB, raw: RawBody, todo_id: str) -> TodoOut:
    """`{"done": true}` sets done_at to the server's now; a To-Do that is already done keeps its done_at
    (INT-16), so a repeated click cannot turn an on-time completion into a late one. `false` clears it."""
    todo = get_in_team(db, Todo, ctx.team_id, todo_id)
    require_writer(ctx)
    body = parse_body(TodoDoneIn, raw)
    meeting = active_meeting_id(db, ctx.team_id)  # FOR SHARE first, then the clock (as in issues.py)
    now = record_now(db)
    done_at = case((Todo.done_at.is_(None), now), else_=Todo.done_at) if body.done else None
    db.execute(
        update(Todo)
        .where(Todo.team_id == ctx.team_id, Todo.id == todo.id)
        .values(done_at=done_at)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    affected = meeting if meeting is not None and todo.created_in_meeting_id == meeting else None
    publish(request, ctx.team_id, ["todos"], meeting_id=affected)
    return views.one_todo(db, ctx.team_id, todo.id, now)


@router.get("/rocks", summary="The current quarter's Rocks", responses=error_responses(401, 404))
def list_rocks(ctx: TeamCtx, db: DB) -> list[RockOut]:
    """Sorted by id, Milestones by due date then id. Status: complete if seeded complete; off track if
    seeded off track or an unfinished Milestone is past due (RULE-4). Progress: done / all Milestones,
    whole percent half up (RULE-5, INT-5). Read-only."""
    return views.rocks(db, ctx.team_id, clock.now(db))
