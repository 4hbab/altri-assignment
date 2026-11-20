"""Teams the caller can access (AUTH-2, AUTH-3, INT-6, INT-8; contracts.md section 4)."""

from __future__ import annotations

from fastapi import APIRouter

from .deps import DB, CurrentUser, TeamCtx, accessible_teams, owner_candidates, team_members
from .schemas import TeamDetailOut, TeamRef, UserOut, UserRef, error_responses

router = APIRouter(prefix="/api/teams", tags=["teams"])


@router.get("", summary="Teams for the header team switcher", responses=error_responses(401))
def list_teams(user: CurrentUser, db: DB) -> list[TeamRef]:
    """The caller's teams (Admins: every team), sorted by name."""
    return [TeamRef(id=tid, name=name) for tid, name in accessible_teams(db, user)]


@router.get(
    "/{team_id}", summary="Team detail: members and owner candidates", responses=error_responses(401, 404)
)
def team_detail(ctx: TeamCtx, db: DB) -> TeamDetailOut:
    """`members` sorted by id; `owner_candidates` (INT-6: the team's Admins and Team Members, plus any
    Admin; never Observers) sorted by name. 404 for a team the caller can't access, same as unknown."""
    return TeamDetailOut(
        id=ctx.team_id,
        name=ctx.team_name,
        members=[UserOut(id=i, name=n, role=r) for i, n, r in team_members(db, ctx.team_id)],  # type: ignore[arg-type]
        owner_candidates=[UserRef(id=i, name=n) for i, n in owner_candidates(db, ctx.team_id)],
    )
