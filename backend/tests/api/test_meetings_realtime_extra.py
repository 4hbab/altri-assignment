"""Step-6 behaviour beyond the original cases (MT-5, MT-7, AUTH-1, INT-4, INT-18).

API-46   an ended meeting's section timer is stopped at ended_at (INT-18): the seeded meetings read
         mt1 Conclude 16:05 -> 16:15 = 600 s (equal is not over), mt2 16:05 -> 16:20 = 900 s (over), and
         the values do not move with the clock.
API-26b  signing out closes the sockets that session opened (4401): a revoked session stops receiving
         team data at once, not only on its next REST call.
API-48   the test reset (which clears every session) closes every open socket with 4401.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest
from websockets.exceptions import ConnectionClosed

from .helpers import (
    LEAD,
    TM_LEAD,
    TM_LEAD_2,
    advance_clock,
    end,
    get_ok,
    mt_path,
    reset_stack,
    start_meeting,
    ws_drain,
    ws_recv_json,
)

pytestmark = pytest.mark.api

AsUser = Callable[[str], httpx.Client]


@pytest.mark.parametrize(("meeting_id", "elapsed", "over"), [("mt1", 600, False), ("mt2", 900, True)])
def test_API_46_ended_meeting_timer_is_stopped_at_ended_at(
    as_user: AsUser, meeting_id: str, elapsed: int, over: bool
) -> None:
    casey = as_user(TM_LEAD)
    s = get_ok(casey, mt_path(LEAD, meeting_id))
    assert (s["section"], s["section_elapsed_seconds"], s["over_time"]) == ("conclude", elapsed, over)
    advance_clock(3600)
    later = get_ok(casey, mt_path(LEAD, meeting_id))
    assert (later["section_elapsed_seconds"], later["over_time"]) == (elapsed, over)


def test_API_46_meeting_ended_by_the_api_keeps_its_final_elapsed(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    advance_clock(100)
    end(casey, mt)
    first = get_ok(casey, mt_path(LEAD, mt))
    assert first["status"] == "ended" and 100 <= first["section_elapsed_seconds"] <= 110
    advance_clock(1000)
    assert get_ok(casey, mt_path(LEAD, mt))["section_elapsed_seconds"] == first["section_elapsed_seconds"]


def _close_code(ws, timeout: float = 3.0) -> int | None:
    try:
        while True:
            ws_recv_json(ws, timeout=timeout)
    except ConnectionClosed as exc:
        return exc.rcvd.code if exc.rcvd is not None else None
    except TimeoutError:
        pytest.fail("the socket stayed open")


def test_API_26b_sign_out_closes_that_sessions_sockets(as_user: AsUser, sockets) -> None:
    casey, blake = as_user(TM_LEAD), as_user(TM_LEAD_2)
    casey_ws, _ = sockets.open(LEAD, casey)
    blake_ws, _ = sockets.open(LEAD, blake)
    ws_drain(casey_ws, quiet=0.2)
    assert casey.delete("/api/session").status_code == 204
    assert _close_code(casey_ws) == 4401
    # another user's socket is untouched and still receives team messages
    r = blake.post("/api/teams/team_lead/issues", json={"title": "After a sign-out"})
    assert r.status_code == 201, r.text
    msgs = ws_drain(blake_ws, quiet=0.5)
    assert any(m["type"] == "invalidate" and "issues" in m["resources"] for m in msgs), msgs


def test_API_48_test_reset_closes_every_socket(as_user: AsUser, sockets) -> None:
    ws, _ = sockets.open(LEAD, as_user(TM_LEAD))
    ws_drain(ws, quiet=0.2)
    reset_stack()
    assert _close_code(ws) == 4401


def test_API_22c_foreign_origin_closes_4403_before_session_and_team_checks() -> None:
    """INT-14 for the WebSocket: a foreign Origin gets the same 4403 whether or not the caller is signed
    in and whether or not the team exists, so the close code reveals nothing about the victim."""
    import websockets.sync.client as wsc
    from websockets.exceptions import ConnectionClosed

    from .helpers import API_URL, LEAD, MISSING_TEAM, TM_LEAD, http_client, login, reset_stack

    reset_stack()
    with http_client() as c:
        login(c, TM_LEAD)
        cookie = f"l10_session={c.cookies['l10_session']}"
    base = API_URL.replace("http", "ws", 1)
    for team, headers in (
        (LEAD, {"Cookie": cookie}),  # signed in, accessible team
        (MISSING_TEAM, {"Cookie": cookie}),  # signed in, no such team
        (LEAD, {}),  # not signed in
    ):
        with wsc.connect(
            f"{base}/api/teams/{team}/ws", origin="http://localhost:4444", additional_headers=headers
        ) as ws:
            try:
                ws.recv(timeout=5)
                raise AssertionError(f"{team}: expected a close, got a message")
            except ConnectionClosed as closed:
                assert closed.rcvd is not None and closed.rcvd.code == 4403, (team, headers, closed.rcvd)
