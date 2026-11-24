"""Session lifetime and growth (AUTH-1 hardening).

API-10e  a session expires SESSION_TTL (30 days, application clock) after sign-in ........ AUTH-1
API-10f  sign-in keeps at most MAX_SESSIONS_PER_USER sessions per user; older cookies are 401 .. AUTH-1
API-43b  GET /api/agenda: the agenda a MeetingState carries, for signed-in users ............ MT-1
"""

from __future__ import annotations

import psycopg
import pytest

from .helpers import DATABASE_URL, TM_LEAD, AsUser, set_clock

pytestmark = pytest.mark.api


def test_API_10e_session_expires_after_its_lifetime(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)  # signed in at the seed's now, 2026-11-11T15:00:00Z
    set_clock("2026-12-11T14:59:59Z")  # one second short of 30 days
    assert casey.get("/api/me").status_code == 200
    set_clock("2026-12-11T15:00:01Z")  # past it
    r = casey.get("/api/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"
    assert as_user(TM_LEAD).get("/api/me").status_code == 200, "signing in again works"


def test_API_10f_sign_in_keeps_at_most_twenty_sessions_per_user(as_user: AsUser) -> None:
    clients = [as_user(TM_LEAD) for _ in range(22)]
    statuses = [c.get("/api/me").status_code for c in clients]
    assert statuses == [401, 401] + [200] * 20, statuses
    with psycopg.connect(DATABASE_URL) as conn:
        (count,) = conn.execute("SELECT count(*) FROM sessions WHERE user_id = %s", (TM_LEAD,)).fetchone()
    assert count == 20
    other = as_user("u2")  # another user's sessions are not touched by Casey's pruning
    assert other.get("/api/me").status_code == 200


def test_API_43b_agenda_matches_the_meeting_state_agenda(as_user: AsUser, anon) -> None:  # type: ignore[no-untyped-def]
    casey = as_user(TM_LEAD)
    agenda = casey.get("/api/agenda").json()
    assert agenda == [
        {"section": "scorecard", "title": "Scorecard", "minutes": 5},
        {"section": "ids", "title": "IDS", "minutes": 60},
        {"section": "conclude", "title": "Conclude", "minutes": 10},
    ]
    started = casey.post("/api/teams/team_lead/meetings").json()
    assert started["agenda"] == agenda
    assert anon.get("/api/agenda").status_code == 401


def test_API_10f_concurrent_sign_ins_respect_the_cap() -> None:
    """Sign-ins of one user are serialized (advisory lock), so 30 at once still leave at most 20 rows."""
    import threading

    from .helpers import http_client, login, reset_stack

    reset_stack()
    barrier = threading.Barrier(30)

    def sign_in() -> None:
        with http_client() as c:
            barrier.wait()
            login(c, TM_LEAD)

    threads = [threading.Thread(target=sign_in) for _ in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with psycopg.connect(DATABASE_URL) as conn:
        (count,) = conn.execute("SELECT count(*) FROM sessions WHERE user_id = %s", (TM_LEAD,)).fetchone()
    assert count == 20


def test_API_10e_an_open_socket_closes_once_its_session_expires(as_user: AsUser) -> None:
    from .helpers import LEAD, ws_close_code, ws_connect, ws_drain

    casey = as_user(TM_LEAD)
    ws = ws_connect(LEAD, {"Cookie": f"l10_session={casey.cookies['l10_session']}"})
    try:
        ws_drain(ws, quiet=0.2)
        ws.send('{"type":"ping"}')
        assert any(m["type"] == "pong" for m in ws_drain(ws, quiet=0.3)), "control: a live session pongs"
        set_clock("2026-12-11T15:00:01Z")  # 30 days and a second after sign-in
        ws.send('{"type":"ping"}')
        assert ws_close_code(ws) == 4401
    finally:
        ws.close()
