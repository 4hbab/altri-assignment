"""Issues: lists, create, priority, solve, and Add To-Do (IS-1..6, RULE-6, INT-1, INT-6; contracts.md
section 4, "Issues").

Check order (app/api/deps.py): team 404 -> Issue 404 -> Observer 403 -> body 422 -> state 409.

Solve is a conditional `UPDATE ... WHERE solved_at IS NULL RETURNING id`: of concurrent solves of one Issue,
exactly one matches (the others wait for its row lock, re-check the condition and match nothing), so one
answers 200 and keeps its note, the rest 409 (contracts.md section 1, "Concurrency").

INT-1: an Issue solved, or a To-Do created, while the team has an active meeting stores that meeting's id
(`solved_in_meeting_id` / `created_in_meeting_id`) in the same transaction (see app/api/writes.py). The
meeting row is locked FOR SHARE first and the clock is read after that, so `end` (which locks it FOR UPDATE
and then reads the clock) either sees the write linked and committed or the write sees the meeting ended
and links nothing; a meeting the app ran counts only its linked records (INT-1, app/summaries.py).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import Field
from sqlalchemy import insert, update

from .. import clock
from ..domain.time import today
from ..errors import conflict, validation_error
from ..models import Issue, Todo
from . import views
from .body import RawBody, json_body, parse_body
from .deps import DB, TeamCtx, get_in_team, is_allowed_owner, require_writer
from .schemas import EntityId, IssueOut, Note, StrictBody, Title, TodoOut, error_responses
from .writes import active_meeting_id, new_id, publish, record_now

router = APIRouter(prefix="/api/teams/{team_id}", tags=["issues"])

TODO_DUE_DAYS = 7  # IS-6: a To-Do is due 7 days after the company-TZ day it was created

Priority = Annotated[int, Field(ge=1, le=5)]
ISSUE_STATUSES = ("unsolved", "solved")


class IssueCreate(StrictBody):
    """IS-3. The owner is always the caller; `owner_id` and every other server-owned field are refused."""

    title: Title
    priority: Priority | None = None


class PriorityIn(StrictBody):
    """IS-4: 1..5, or null to clear."""

    priority: Priority | None


class SolveIn(StrictBody):
    """IS-5: a non-blank resolution note (trimmed, at most 2000 characters)."""

    note: Note


class TodoCreate(StrictBody):
    """IS-6. `owner_id` must be an allowed owner of the team (INT-6). The due date is set by the server."""

    title: Title
    owner_id: EntityId


@router.get("/issues", summary="Unsolved or solved Issues", responses=error_responses(401, 404, 422))
def list_issues(
    ctx: TeamCtx,
    db: DB,
    status: Annotated[
        str,
        Query(
            description="`unsolved` (default): Issue order (RULE-6). `solved`: most recently first.",
            # Documented as an enum; still parsed by the route (not FastAPI), so a bad value keeps the
            # 404-before-422 check order and gets the error envelope (API-01b pattern).
            json_schema_extra={"enum": list(ISSUE_STATUSES)},
        ),
    ] = "unsolved",
) -> list[IssueOut]:
    """`unsolved`: priority 5 to 1, then no priority; oldest first; ties by id (RULE-6, INT-7).
    `solved`: most recently solved first, ties by id ascending, with solved time and note (IS-2)."""
    if status not in ISSUE_STATUSES:
        raise validation_error("status", "status must be unsolved or solved")
    now = clock.now(db)
    if status == "solved":
        return views.solved_issues(db, ctx.team_id, now)
    return views.unsolved_issues(db, ctx.team_id, now)


@router.post(
    "/issues",
    status_code=201,
    summary="Create an Issue",
    openapi_extra=json_body(IssueCreate),
    responses=error_responses(401, 403, 404, 413, 415, 422),
)
def create_issue(request: Request, ctx: TeamCtx, db: DB, raw: RawBody) -> IssueOut:
    """IS-3: the title is required, the priority optional; the owner is the caller."""
    require_writer(ctx)
    body = parse_body(IssueCreate, raw)
    now = record_now(db)
    issue_id = new_id("i")
    db.execute(
        insert(Issue).values(
            id=issue_id,
            team_id=ctx.team_id,
            title=body.title,
            owner_id=ctx.user.id,
            priority=body.priority,
            created_at=now,
        )
    )
    db.commit()
    publish(request, ctx.team_id, ["issues"])
    return views.one_issue(db, ctx.team_id, issue_id, now)


@router.patch(
    "/issues/{issue_id}",
    summary="Set or clear an Issue's priority",
    openapi_extra=json_body(PriorityIn),
    responses=error_responses(401, 403, 404, 409, 413, 415, 422),
)
def set_priority(request: Request, ctx: TeamCtx, db: DB, raw: RawBody, issue_id: str) -> IssueOut:
    """IS-4: `{"priority": 1..5 | null}` on an unsolved Issue; the unsolved list reorders by RULE-6. A solved
    Issue has left the list, so its priority is history: 409 (a conditional update, so a solve racing this
    change wins cleanly)."""
    issue = get_in_team(db, Issue, ctx.team_id, issue_id)
    require_writer(ctx)
    body = parse_body(PriorityIn, raw)
    changed = db.execute(
        update(Issue)
        .where(Issue.team_id == ctx.team_id, Issue.id == issue.id, Issue.solved_at.is_(None))
        .values(priority=body.priority)
        .returning(Issue.id)
        .execution_options(synchronize_session=False)
    ).scalar_one_or_none()
    if changed is None:
        db.rollback()
        raise conflict("This Issue is solved; its priority can no longer change")
    db.commit()
    publish(request, ctx.team_id, ["issues"])
    return views.one_issue(db, ctx.team_id, issue.id, clock.now(db))


@router.post(
    "/issues/{issue_id}/solve",
    summary="Solve an Issue",
    openapi_extra=json_body(SolveIn),
    responses=error_responses(401, 403, 404, 409, 413, 415, 422),
)
def solve_issue(request: Request, ctx: TeamCtx, db: DB, raw: RawBody, issue_id: str) -> IssueOut:
    """IS-5: records the note and the server time. Already solved -> 409 (the first note is kept)."""
    issue = get_in_team(db, Issue, ctx.team_id, issue_id)
    require_writer(ctx)
    body = parse_body(SolveIn, raw)
    meeting = active_meeting_id(db, ctx.team_id)  # FOR SHARE: the meeting cannot end until we commit
    now = record_now(db)  # read after the lock, so a linked solve is never stamped before `end` waited
    solved = db.execute(
        update(Issue)
        .where(Issue.team_id == ctx.team_id, Issue.id == issue.id, Issue.solved_at.is_(None))
        .values(solved_at=now, resolution_note=body.note, solved_in_meeting_id=meeting)
        .returning(Issue.id)
        .execution_options(synchronize_session=False)
    ).scalar_one_or_none()
    if solved is None:
        db.rollback()
        raise conflict("This Issue is already solved")
    db.commit()
    publish(request, ctx.team_id, ["issues"], meeting_id=meeting)
    return views.one_issue(db, ctx.team_id, issue.id, now)


@router.post(
    "/issues/{issue_id}/todos",
    status_code=201,
    summary="Add a To-Do from an Issue",
    openapi_extra=json_body(TodoCreate),
    responses=error_responses(401, 403, 404, 413, 415, 422),
)
def add_todo(request: Request, ctx: TeamCtx, db: DB, raw: RawBody, issue_id: str) -> TodoOut:
    """IS-6: due 7 days after today (company time zone), linked to the Issue. Allowed on solved Issues.
    The owner must be one of the team's Admins or Team Members, or any Admin (INT-6), else 422."""
    issue = get_in_team(db, Issue, ctx.team_id, issue_id)
    require_writer(ctx)
    body = parse_body(TodoCreate, raw)
    if not is_allowed_owner(db, ctx.team_id, body.owner_id):
        raise validation_error("owner_id", "The owner must be an Admin or a Team Member of this team")
    meeting = active_meeting_id(db, ctx.team_id)  # FOR SHARE, then the clock (see solve_issue)
    now = record_now(db)
    todo_id = new_id("t")
    db.execute(
        insert(Todo).values(
            id=todo_id,
            team_id=ctx.team_id,
            title=body.title,
            owner_id=body.owner_id,
            due_date=today(now) + timedelta(days=TODO_DUE_DAYS),
            done_at=None,
            created_at=now,
            source_issue_id=issue.id,
            created_in_meeting_id=meeting,
        )
    )
    db.commit()
    publish(request, ctx.team_id, ["todos"], meeting_id=meeting)
    return views.one_todo(db, ctx.team_id, todo_id, now)
