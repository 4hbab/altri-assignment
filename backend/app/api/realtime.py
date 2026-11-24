"""The team WebSocket, `WS /api/teams/{team_id}/ws` (contracts.md section 4, "Real-time"; MT-6, MT-7,
AUTH-3, INT-8).

Handshake. The socket is accepted first, so a refusal is a close code the client can read, never data:
1. an `Origin` header that is present must be exactly one of `allowed_origins` (no prefix matching; `null`
   is refused; a repeated header is refused), else close 4403. It is checked first (INT-14), so a foreign
   page cannot use the close code to learn whether the victim is signed in or can access the team. A
   missing Origin is accepted: browsers always send it, so cross-site hijacking needs a present, foreign
   Origin, and a non-browser client must hold a valid session cookie anyway (API-22b);
2. the `l10_session` cookie must name a live session (deps.resolve_session), else close 4401;
3. the team must be one the user can access (deps.find_accessible_team, the same rule as REST: a missing
   team and another team's are identical), else close 4404;
4. at registration (on the event loop): a session revoked, or a test reset, since step 2 closes 4401, and a
   session that already has MAX_SOCKETS_PER_SESSION sockets open closes 4429 (app/broadcast.py).

Client frames are capped at 4 KiB by the server (uvicorn `--ws-max-size 4096`, Dockerfile and
scripts/native-stack.sh); a ping is 15 bytes.

Then the server sends `{"type":"hello","server_now","meeting": MeetingState|null}` (the snapshot a late
joiner, a refresh or a reconnect starts from, MT-7) and from then on every team message from
app/broadcast.py. The channel is server -> client only: a client may send `{"type":"ping"}` (answered with
`{"type":"pong"}`); anything else gets `{"type":"error","code":"unsupported"}` and changes nothing
(API-23). Every action goes through REST, so authorization lives in one place (app/api/deps.py).

Database work runs in the threadpool with its own short-lived session, so the event loop never blocks and
no transaction stays open while a socket is idle.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, FastAPI, WebSocket
from starlette.concurrency import run_in_threadpool

from .. import clock
from ..broadcast import (
    CLOSE_FORBIDDEN_ORIGIN,
    CLOSE_NOT_FOUND,
    CLOSE_UNAUTHENTICATED,
    Connection,
    WebSocketBroadcaster,
    encode,
)
from ..config import Settings
from ..db import SessionFactory
from . import meeting_views
from .deps import SESSION_COOKIE, Principal, find_accessible_team, resolve_session

router = APIRouter(tags=["realtime"])

MAX_CLIENT_MESSAGE = 1024  # a ping is 15 bytes; anything larger is not worth parsing
PONG = encode({"type": "pong"})
UNSUPPORTED = encode({"type": "error", "code": "unsupported"})


def _origin_allowed(websocket: WebSocket, settings: Settings) -> bool:
    origins = websocket.headers.getlist("origin")
    if not origins:
        return True
    return len(origins) == 1 and origins[0].strip().rstrip("/") in settings.allowed_origins


@dataclass(frozen=True)
class Authorized:
    principal: Principal
    team_id: str  # the canonical id of the team row (find_accessible_team), not the raw path segment


def _authorize(app: FastAPI, token: str | None, team_id: str) -> tuple[int | None, Authorized | None]:
    """(close code, None) for a refused handshake, (None, authorized) otherwise. Session, then team."""
    factory: SessionFactory = app.state.session_factory
    with factory() as db:
        principal = resolve_session(db, token)
        if principal is None:
            return CLOSE_UNAUTHENTICATED, None
        team = find_accessible_team(db, principal, team_id)
        if team is None:
            return CLOSE_NOT_FOUND, None
        return None, Authorized(principal=principal, team_id=team[0])


def _session_alive(app: FastAPI, token: str | None) -> bool:
    """Whether the socket's session is still valid: not revoked, deleted or expired (AUTH-1). Checked on
    every client ping, so a socket does not outlive its session's 30 days."""
    factory: SessionFactory = app.state.session_factory
    with factory() as db:
        return resolve_session(db, token) is not None


def _attach(app: FastAPI, conn: Connection) -> None:
    """Read the hello snapshot and register the socket under the team's ordering lock (app/broadcast.py),
    so no message read before the snapshot is delivered after it."""
    broadcaster: WebSocketBroadcaster = app.state.broadcaster
    factory: SessionFactory = app.state.session_factory
    with broadcaster.ordered(conn.team_id), factory() as db:
        now = clock.now(db)
        state = meeting_views.active_meeting(db, conn.team_id, now)
        db.rollback()
        hello: dict[str, Any] = {
            "type": "hello",
            "server_now": clock.format_ts_ms(now),
            "meeting": None if state is None else state.model_dump(mode="json"),
        }
        broadcaster.attach(conn, hello)


def _is_ping(text: str | None) -> bool:
    if text is None or len(text) > MAX_CLIENT_MESSAGE:
        return False
    try:
        message = json.loads(text)
    except ValueError:
        return False
    return isinstance(message, dict) and message.get("type") == "ping"


@router.websocket("/api/teams/{team_id}/ws")
async def team_socket(websocket: WebSocket, team_id: str) -> None:
    app: FastAPI = websocket.app
    settings: Settings = app.state.settings
    await websocket.accept()
    # Origin first (INT-14, as for REST writes): a foreign page learns nothing about the victim's session
    # or team access from the close code, because every foreign-Origin handshake closes 4403 the same way.
    if not _origin_allowed(websocket, settings):
        await websocket.close(CLOSE_FORBIDDEN_ORIGIN)
        return
    broadcaster: WebSocketBroadcaster = app.state.broadcaster
    # Read on the loop BEFORE the session is read: a reset that lands during the handshake makes the
    # registration refuse this socket (app/broadcast.py, "Registration races").
    generation = broadcaster.generation
    token = websocket.cookies.get(SESSION_COOKIE)
    code, auth = await run_in_threadpool(_authorize, app, token, team_id)
    if code is not None or auth is None:
        await websocket.close(code or CLOSE_UNAUTHENTICATED)
        return

    # The registry is keyed by the team row's own id, never by the raw path segment.
    conn = Connection(websocket, auth.team_id, auth.principal.session_id, generation)
    try:
        await run_in_threadpool(_attach, app, conn)
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            if not _is_ping(message.get("text")):
                conn.offer(UNSUPPORTED)
            elif await run_in_threadpool(_session_alive, app, token):
                conn.offer(PONG)
            else:  # expired (or revoked, deleted) since the handshake
                await websocket.close(CLOSE_UNAUTHENTICATED)
                break
    except Exception:  # noqa: BLE001 - a broken transport ends this socket only
        pass
    finally:
        broadcaster.detach(conn)
