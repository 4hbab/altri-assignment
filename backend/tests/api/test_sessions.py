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
