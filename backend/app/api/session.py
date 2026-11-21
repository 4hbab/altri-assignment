"""Sign-in, sign-out and identity (AUTH-1, AUTH-2; contracts.md section 4, "Session and identity").

Sign-in is a seeded user switcher (no passwords, AUTH-1): `POST /api/session {"user_id"}` creates a
server-side session. The cookie carries a random 256-bit token (`secrets.token_urlsafe(32)`); the
`sessions` row stores only its SHA-256, so a database leak yields no usable cookies. Sign-out revokes the
row, so a copy of the cookie is useless afterwards (API-26b).

Cookie: `l10_session`, HttpOnly, SameSite=Lax, Path=/. It has no `Secure` flag by default because the
stack is served over plain http on localhost; set `SESSION_COOKIE_SECURE=true` behind HTTPS. Sessions end
at sign-out (no server-side expiry; a known limitation of the user-switcher sign-in).
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Request, Response
from sqlalchemy import select, update

from .. import clock
from ..config import Settings
from ..errors import validation_error
from ..models import SessionRow, User
from .body import RawBody, json_body, parse_body
from .deps import DB, SESSION_COOKIE, CurrentUser, accessible_teams, hash_token, resolve_session
from .schemas import EntityId, MeOut, StrictBody, TeamRef, UserOut, error_responses

router = APIRouter(prefix="/api", tags=["session"])


class SignIn(StrictBody):
    user_id: EntityId


def _cookie_options(request: Request) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    return {"path": "/", "httponly": True, "samesite": "lax", "secure": settings.session_cookie_secure}


@router.get("/users", summary="List users for the sign-in switcher (public)")
def list_users(db: DB) -> list[UserOut]:
    """Every user's id, name and role, sorted by id. Nothing else (no emails) on this public endpoint."""
    rows = db.execute(select(User.id, User.name, User.role).order_by(User.id))
    return [UserOut(id=r.id, name=r.name, role=r.role) for r in rows]


@router.post(
    "/session",
    summary="Sign in as a seeded user (public)",
    openapi_extra=json_body(SignIn),
    responses=error_responses(403, 413, 415, 422),
)
def sign_in(request: Request, response: Response, db: DB, raw: RawBody) -> UserOut:
    """Creates a session and sets the `l10_session` cookie. An unknown user is 422 and sets no cookie.
    A valid session the request already carried is revoked (one browser, one session)."""
    body = parse_body(SignIn, raw)
    user = db.get(User, body.user_id)
    if user is None:
        raise validation_error("user_id", "Unknown user")
    now = clock.truncate_to_seconds(clock.now(db))
    previous = resolve_session(db, request.cookies.get(SESSION_COOKIE))
    if previous is not None:
        db.execute(update(SessionRow).where(SessionRow.id == previous.session_id).values(revoked_at=now))
    token = secrets.token_urlsafe(32)
    db.add(SessionRow(id=hash_token(token), user_id=user.id, created_at=now, revoked_at=None))
    db.commit()
    if previous is not None:
        request.app.state.broadcaster.close_session(previous.session_id)
    response.set_cookie(SESSION_COOKIE, token, **_cookie_options(request))  # type: ignore[arg-type]
    return UserOut(id=user.id, name=user.name, role=user.role)  # type: ignore[arg-type]


@router.delete(
    "/session",
    status_code=204,
    summary="Sign out",
    response_class=Response,
    responses=error_responses(401, 403, 415),
)
def sign_out(request: Request, user: CurrentUser, db: DB) -> Response:
    """Revokes the session server-side (a replayed cookie is then 401) and clears the cookie."""
    now = clock.truncate_to_seconds(clock.now(db))
    db.execute(
        update(SessionRow)
        .where(SessionRow.id == user.session_id, SessionRow.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.commit()
    # Sockets opened with this session stop receiving team data too (they were authorized by it).
    request.app.state.broadcaster.close_session(user.session_id)
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, **_cookie_options(request))  # type: ignore[arg-type]
    return response


@router.get("/me", summary="The signed-in user and their teams", responses=error_responses(401))
def me(user: CurrentUser, db: DB) -> MeOut:
    teams = [TeamRef(id=tid, name=name) for tid, name in accessible_teams(db, user)]
    return MeOut(id=user.id, name=user.name, role=user.role, teams=teams)  # type: ignore[arg-type]
