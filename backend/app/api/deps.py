"""Identity and authorization: the ONE place that decides who may see and do what (AUTH-1..5, INT-6,
INT-8; contracts.md sections 1 and 4).

Every team-scoped route follows the contract's check order

    401 unauthenticated -> 404 team -> 404 resource in the team -> 403 role/position -> 422 input -> 409 state

and gets there with the same building blocks:

- `CurrentUser` (dependency): the `l10_session` cookie -> a sessions row that is not revoked -> the user.
  Anything else is 401. Session ids are random 256-bit tokens; the database stores only their SHA-256.
- `TeamCtx` (dependency): resolves the `{team_id}` path parameter WITHIN the caller's accessible teams
  (Admin: every team; everyone else: their memberships). A team that doesn't exist and a team the caller
  can't access give the identical 404 body (INT-8). Team routes must name the path parameter `team_id`.
- `get_in_team(db, Model, ctx.team_id, id)`: a sub-resource (Measurable, Issue, Todo, Meeting) is looked up
  `WHERE team_id = :team AND id = :id`, so a guessed id from another team is the same 404 as an unknown id
  (AUTH-3, API-07). Never load a sub-resource by id alone.
- `require_writer(ctx)`: Observers never write (403). Position checks (facilitator, attendee) are made by
  the route after the resource lookup, also before the body is parsed.
- `owner_candidates` / `is_allowed_owner`: INT-6, a team's Admin and Team Member members plus any Admin.

Bodies are parsed after all of this (see app/api/body.py). Routes are plain `def` functions (FastAPI runs
them in its threadpool) with one SQLAlchemy Session per request (`DB`). A write commits, then broadcasts:
nothing is ever sent for an uncommitted change.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from fastapi import Depends
from fastapi.security import APIKeyCookie
from sqlalchemy import ColumnElement, exists, or_, select
from sqlalchemy.orm import Session

from .. import clock
from ..db import get_db
from ..errors import forbidden, not_found, unauthenticated
from ..models import Issue, Measurable, Meeting, Membership, SessionRow, Team, Todo, User
from .schemas import ID_MAX

SESSION_COOKIE = "l10_session"
MAX_TOKEN_LENGTH = 256  # real tokens are 43 characters; anything far longer is not worth hashing
# A session lasts at most this long from sign-in (on the application clock), then the cookie is 401.
SESSION_TTL = timedelta(days=30)
# Sign-in keeps at most this many sessions per user (newest first) and deletes the rest, so anonymous
# sign-ins cannot grow the table without bound.
MAX_SESSIONS_PER_USER = 20

DB = Annotated[Session, Depends(get_db)]

session_cookie = APIKeyCookie(
    name=SESSION_COOKIE,
    auto_error=False,
    scheme_name="session",
    description="Set by POST /api/session (HttpOnly, SameSite=Lax). Sign-out revokes it server-side.",
)


def hash_token(token: str) -> str:
    """The sessions.id stored for a cookie token. A database leak does not reveal usable cookies."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Principal:
    id: str
    name: str
    role: str
    session_id: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def can_write(self) -> bool:
        """AUTH-4: Admins and Team Members write (within teams they can access); Observers never do."""
        return self.role in ("admin", "team_member")


def resolve_session(db: Session, token: str | None) -> Principal | None:
    """The signed-in user for a cookie token, or None (missing, unknown, tampered, revoked or expired).
    Shared by the REST dependency and the WebSocket handshake."""
    if not token or len(token) > MAX_TOKEN_LENGTH or "\x00" in token:
        return None
    session_id = hash_token(token)
    row = db.execute(
        select(User.id, User.name, User.role)
        .join(SessionRow, SessionRow.user_id == User.id)
        .where(
            SessionRow.id == session_id,
            SessionRow.revoked_at.is_(None),
            SessionRow.created_at > clock.now(db) - SESSION_TTL,
        )
    ).one_or_none()
    if row is None:
        return None
    return Principal(id=row.id, name=row.name, role=row.role, session_id=session_id)


def current_user(db: DB, token: Annotated[str | None, Depends(session_cookie)]) -> Principal:
    principal = resolve_session(db, token)
    if principal is None:
        raise unauthenticated()
    return principal


CurrentUser = Annotated[Principal, Depends(current_user)]


# ------------------------------------------------------------------------------------------ teams


@dataclass(frozen=True)
class TeamContext:
    team_id: str
    team_name: str
    user: Principal


TEAM_NOT_FOUND = "Team not found"


def accessible_teams(db: Session, user: Principal) -> list[tuple[str, str]]:
    """(id, name) of every team the user can access, sorted by name (then id). AUTH-2."""
    stmt = select(Team.id, Team.name).order_by(Team.name, Team.id)
    if not user.is_admin:
        stmt = stmt.join(Membership, Membership.team_id == Team.id).where(Membership.user_id == user.id)
    return [(r.id, r.name) for r in db.execute(stmt)]


def is_lookup_id(value: str) -> bool:
    """False for a string that cannot be a stored id: longer than ID_MAX, or containing a NUL byte (which
    Postgres text cannot hold; querying with it raises instead of matching nothing). Such ids are simply
    not found, without a query (AUTH-5)."""
    return 0 < len(value) <= ID_MAX and "\x00" not in value


def find_accessible_team(db: Session, user: Principal, team_id: str) -> tuple[str, str] | None:
    if not is_lookup_id(team_id):
        return None
    stmt = select(Team.id, Team.name).where(Team.id == team_id)
    if not user.is_admin:
        stmt = stmt.join(Membership, Membership.team_id == Team.id).where(Membership.user_id == user.id)
    row = db.execute(stmt).one_or_none()
    return None if row is None else (row.id, row.name)


def team_context(team_id: str, user: CurrentUser, db: DB) -> TeamContext:
    """The `{team_id}` path parameter, resolved within the caller's access. Missing and inaccessible
    teams raise the same 404 (INT-8)."""
    found = find_accessible_team(db, user, team_id)
    if found is None:
        raise not_found(TEAM_NOT_FOUND)
    return TeamContext(team_id=found[0], team_name=found[1], user=user)


TeamCtx = Annotated[TeamContext, Depends(team_context)]


# ------------------------------------------------------------------------------------------ sub-resources


RESOURCE_NAMES: dict[type, str] = {
    Measurable: "Measurable",
    Issue: "Issue",
    Todo: "To-Do",
    Meeting: "Meeting",
}


def get_in_team[TeamScoped: (Measurable, Issue, Todo, Meeting)](
    db: Session,
    model: type[TeamScoped],
    team_id: str,
    resource_id: str,
    *,
    for_update: bool = False,
    for_share: bool = False,
) -> TeamScoped:
    """The row `resource_id` of `model` in team `team_id`, else 404 `"<Resource> not found"`, the same for
    an unknown id and for another team's id (AUTH-3, INT-8). `for_update` locks the row (SELECT ... FOR
    UPDATE) for a read-modify-write; `for_share` takes a shared lock (FOR SHARE), so the row cannot change
    (e.g. a meeting cannot end) until this transaction ends. An id that cannot exist (NUL byte, too long)
    is the same 404."""
    if not is_lookup_id(resource_id):
        raise not_found(f"{RESOURCE_NAMES[model]} not found")
    stmt = select(model).where(model.team_id == team_id, model.id == resource_id)
    if for_update:
        stmt = stmt.with_for_update()
    elif for_share:
        stmt = stmt.with_for_update(read=True)
    row = db.execute(stmt).scalar_one_or_none()
    if row is None:
        raise not_found(f"{RESOURCE_NAMES[model]} not found")
    return row


# ------------------------------------------------------------------------------------------ roles


def require_writer(ctx: TeamContext) -> None:
    """403 for an Observer (AUTH-4). Call it after the resource lookup and before parsing the body."""
    if not ctx.user.can_write:
        raise forbidden("Observers can view this team but cannot change anything")


def _owner_filter(team_id: str) -> ColumnElement[bool]:
    """INT-6: Admins (any team), or Team Members who are members of the team. Never Observers."""
    is_member = exists().where(Membership.user_id == User.id, Membership.team_id == team_id)
    return or_(User.role == "admin", (User.role == "team_member") & is_member)


def owner_candidates(db: Session, team_id: str) -> Sequence[tuple[str, str]]:
    """(id, name) of the allowed owners of the team's Issues and To-Dos, sorted by name (then id)."""
    stmt = select(User.id, User.name).where(_owner_filter(team_id)).order_by(User.name, User.id)
    return [(r.id, r.name) for r in db.execute(stmt)]


def is_allowed_owner(db: Session, team_id: str, user_id: str) -> bool:
    stmt = select(User.id).where(User.id == user_id, _owner_filter(team_id))
    return db.execute(stmt).first() is not None


def team_members(db: Session, team_id: str) -> Sequence[tuple[str, str, str]]:
    """(id, name, role) of the team's members, sorted by id."""
    stmt = (
        select(User.id, User.name, User.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.team_id == team_id)
        .order_by(User.id)
    )
    return [(r.id, r.name, r.role) for r in db.execute(stmt)]
