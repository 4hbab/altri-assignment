"""Real-time channel at API level: API-48..API-51 (handshake rules are API-22, client messages API-23).

API-48  hello snapshot on connect and on reconnect ............... MT-7, INT-4
API-49  meeting broadcasts within 1 s, only to the same team ...... MT-6, AUTH-3
API-50  invalidate per resource within 1 s, only to the same team . MT-6, AUTH-3, SC-2, IS-*, TD-3
API-51  time_sync after a test clock change; ping / pong ......... INT-4, MT-5
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import httpx
import pytest

from .helpers import (
    ADMIN,
    LEAD,
    OBS_LEAD,
    OPS,
    SALES,
    TM_LEAD,
    TM_LEAD_2,
    TM_OPS,
    TM_SALES,
    advance,
    advance_clock,
    assert_timer_consistent,
    end,
    is_team_event,
    join,
    rate,
    set_clock,
    start_meeting,
    strip_volatile,
    to_conclude,
    ts,
    ws_assert_silent,
    ws_drain,
    ws_recv_json,
    ws_wait_for,
)

pytestmark = pytest.mark.api

AsUser = Callable[[str], httpx.Client]
SYNC_BUDGET_S = 1.0  # MT-6: "within about a second"


def meeting_msg(meeting_id: str, pred: Callable[[dict], bool] = lambda m: True) -> Callable[[dict], bool]:
    return lambda msg: (
        msg["type"] == "meeting" and msg["meeting"]["id"] == meeting_id and pred(msg["meeting"])
    )


def invalidates(resource: str) -> Callable[[dict], bool]:
    return lambda msg: msg["type"] == "invalidate" and resource in msg.get("resources", [])


# ---------------------------------------------------------------------------
# API-48: hello snapshot
# ---------------------------------------------------------------------------
def test_API_48_hello_without_active_meeting(as_user: AsUser, sockets) -> None:
    casey = as_user(TM_LEAD)
    clock = ts(casey.get("/api/clock").json()["now"])
    _, hello = sockets.open(LEAD, casey)
    assert hello["meeting"] is None
    assert clock <= ts(hello["server_now"]) <= clock + timedelta(seconds=15)


def test_API_48_hello_snapshot_matches_rest_state_and_reconnect_resnapshots(as_user: AsUser, sockets) -> None:
    casey, blake = as_user(TM_LEAD), as_user(TM_LEAD_2)
    mt = start_meeting(casey)["id"]
    join(blake, mt)
    _, hello = sockets.open(LEAD, blake)
    assert hello["meeting"]["id"] == mt and hello["meeting"]["section"] == "scorecard"
    rest = casey.get(f"/api/teams/team_lead/meetings/{mt}").json()
    assert strip_volatile(hello["meeting"]) == strip_volatile(rest)
    assert_timer_consistent(hello["meeting"])

    # the facilitator moves on and time passes while Blake is disconnected
    advance(casey, mt, "scorecard")
    advance_clock(120)
    ws2, hello2 = sockets.open(LEAD, blake)  # reconnect (MT-7)
    m = hello2["meeting"]
    assert m["id"] == mt and m["section"] == "ids"
    assert 120 <= m["section_elapsed_seconds"] <= 135
    assert_timer_consistent(m)
    assert [a["id"] for a in m["attendees"]] == [TM_LEAD_2, TM_LEAD]
    assert abs((ts(hello2["server_now"]) - ts(m["server_now"])).total_seconds()) <= 1


def test_API_48_observer_and_admin_late_join_get_snapshot(as_user: AsUser, sockets) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    to_conclude(casey, mt)
    rate(casey, mt, 8)
    for user_id in (OBS_LEAD, ADMIN):
        _, hello = sockets.open(LEAD, as_user(user_id))
        assert hello["meeting"]["id"] == mt
        assert hello["meeting"]["section"] == "conclude"
        assert hello["meeting"]["average_rating"] == 8.0


# ---------------------------------------------------------------------------
# API-49: meeting messages reach the team within 1 s, and never another team
# ---------------------------------------------------------------------------
def test_API_49_meeting_changes_broadcast_to_team_only(as_user: AsUser, sockets) -> None:
    casey, blake, ellis = as_user(TM_LEAD), as_user(TM_LEAD_2), as_user(OBS_LEAD)
    lead_ws, _ = sockets.open(LEAD, ellis)  # an Observer of the team: must receive everything
    sales_ws, _ = sockets.open(SALES, as_user(TM_SALES))
    ops_ws, _ = sockets.open(OPS, as_user(TM_OPS))

    s = start_meeting(casey)
    mt = s["id"]
    msg = ws_wait_for(lead_ws, meeting_msg(mt, lambda m: m["status"] == "active"), SYNC_BUDGET_S, "start")
    assert msg["meeting"]["facilitator"]["id"] == TM_LEAD and msg["meeting"]["section"] == "scorecard"

    join(blake, mt)
    ws_wait_for(
        lead_ws,
        meeting_msg(mt, lambda m: TM_LEAD_2 in [a["id"] for a in m["attendees"]]),
        SYNC_BUDGET_S,
        "join",
    )

    advance(casey, mt, "scorecard")
    msg = ws_wait_for(
        lead_ws, meeting_msg(mt, lambda m: m["section"] == "ids"), SYNC_BUDGET_S, "advance to IDS"
    )
    assert msg["meeting"]["section_elapsed_seconds"] <= 5

    advance(casey, mt, "ids")
    ws_wait_for(
        lead_ws, meeting_msg(mt, lambda m: m["section"] == "conclude"), SYNC_BUDGET_S, "advance to Conclude"
    )

    rate(blake, mt, 9)
    msg = ws_wait_for(
        lead_ws,
        meeting_msg(mt, lambda m: m["ratings"] == [{"user_id": TM_LEAD_2, "rating": 9}]),
        SYNC_BUDGET_S,
        "rating",
    )
    assert msg["meeting"]["average_rating"] == 9.0

    end(casey, mt)
    msg = ws_wait_for(lead_ws, meeting_msg(mt, lambda m: m["status"] == "ended"), SYNC_BUDGET_S, "end")
    assert msg["meeting"]["ended_at"] is not None

    for other in (sales_ws, ops_ws):
        ws_assert_silent(other, is_team_event, SYNC_BUDGET_S, "Leadership event on another team's socket")


def test_API_49_every_attendee_socket_receives_the_advance(as_user: AsUser, sockets) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    followers = [as_user(u) for u in (TM_LEAD_2, OBS_LEAD, ADMIN)]
    socks = []
    for c in followers:
        join(c, mt)
        ws, _ = sockets.open(LEAD, c)
        socks.append(ws)
    facilitator_ws, _ = sockets.open(LEAD, casey)
    for ws in [*socks, facilitator_ws]:
        ws_drain(ws, quiet=0.2)

    state = advance(casey, mt, "scorecard")
    for ws in [*socks, facilitator_ws]:
        msg = ws_wait_for(ws, meeting_msg(mt, lambda m: m["section"] == "ids"), SYNC_BUDGET_S, "advance")
        assert msg["meeting"]["section_started_at"] == state["section_started_at"]


# ---------------------------------------------------------------------------
# API-50: invalidate messages for data changes, team-scoped
# ---------------------------------------------------------------------------
DataChange = tuple[str, str, str, dict[str, Any] | None, str]
LEAD_CHANGES: list[DataChange] = [
    ("score", "PUT", "/api/teams/team_lead/measurables/m1/scores/2026-11-09", {"value": 12}, "scorecard"),
    ("make_issue", "POST", "/api/teams/team_lead/measurables/m3/scores/2026-11-02/issue", None, "issues"),
    ("create_issue", "POST", "/api/teams/team_lead/issues", {"title": "Realtime probe"}, "issues"),
    ("priority", "PATCH", "/api/teams/team_lead/issues/i4", {"priority": 5}, "issues"),
    (
        "add_todo",
        "POST",
        "/api/teams/team_lead/issues/i3/todos",
        {"title": "RT to-do", "owner_id": "u4"},
        "todos",
    ),
    ("solve", "POST", "/api/teams/team_lead/issues/i1/solve", {"note": "Solved live"}, "issues"),
    ("todo_done", "PATCH", "/api/teams/team_lead/todos/t31", {"done": True}, "todos"),
    ("todo_undo", "PATCH", "/api/teams/team_lead/todos/t20", {"done": False}, "todos"),
]


@pytest.mark.parametrize(
    ("name", "method", "path", "body", "resource"), LEAD_CHANGES, ids=[c[0] for c in LEAD_CHANGES]
)
def test_API_50_data_change_invalidates_same_team_within_1s(
    as_user: AsUser, sockets, name: str, method: str, path: str, body: dict | None, resource: str
) -> None:
    blake = as_user(TM_LEAD_2)
    lead_ws, _ = sockets.open(LEAD, as_user(TM_LEAD))
    observer_ws, _ = sockets.open(LEAD, as_user(OBS_LEAD))
    sales_ws, _ = sockets.open(SALES, as_user(TM_SALES))

    r = blake.request(method, path, json=body) if body is not None else blake.request(method, path)
    assert r.status_code in (200, 201), f"{name}: {r.status_code} {r.text}"

    for ws in (lead_ws, observer_ws):
        msg = ws_wait_for(ws, invalidates(resource), SYNC_BUDGET_S, f"invalidate {resource} after {name}")
        assert set(msg["resources"]) <= {"scorecard", "issues", "todos", "rocks"}
    ws_assert_silent(sales_ws, is_team_event, SYNC_BUDGET_S, f"Leadership {name} on the Sales socket")


def test_API_50_refused_write_broadcasts_nothing(as_user: AsUser, sockets) -> None:
    lead_ws, _ = sockets.open(LEAD, as_user(TM_LEAD))
    observer = as_user(OBS_LEAD)
    r = observer.put("/api/teams/team_lead/measurables/m1/scores/2026-11-09", json={"value": 1})
    assert r.status_code == 403
    r = as_user(TM_LEAD_2).post("/api/teams/team_lead/issues", json={"title": "   "})
    assert r.status_code == 422
    ws_assert_silent(lead_ws, is_team_event, SYNC_BUDGET_S, "broadcast for a refused write")


def test_API_50_sales_change_does_not_reach_leadership(as_user: AsUser, sockets) -> None:
    lead_ws, _ = sockets.open(LEAD, as_user(TM_LEAD))
    sales_ws, _ = sockets.open(SALES, as_user("u7"))
    finley = as_user(TM_SALES)
    assert finley.post("/api/teams/team_sales/issues", json={"title": "Sales only"}).status_code == 201
    ws_wait_for(sales_ws, invalidates("issues"), SYNC_BUDGET_S, "invalidate issues on Sales")
    start_meeting(finley, SALES)
    ws_wait_for(sales_ws, lambda m: m["type"] == "meeting", SYNC_BUDGET_S, "Sales meeting start")
    ws_assert_silent(lead_ws, is_team_event, SYNC_BUDGET_S, "Sales event on the Leadership socket")


# ---------------------------------------------------------------------------
# API-51: time_sync and ping
# ---------------------------------------------------------------------------
def test_API_51_clock_advance_broadcasts_time_sync(as_user: AsUser, sockets) -> None:
    lead_ws, _ = sockets.open(LEAD, as_user(TM_LEAD))
    sales_ws, _ = sockets.open(SALES, as_user(TM_SALES))
    now = ts(advance_clock(360))
    for ws in (lead_ws, sales_ws):
        msg = ws_wait_for(ws, lambda m: m["type"] == "time_sync", SYNC_BUDGET_S, "time_sync after advance")
        assert abs((ts(msg["server_now"]) - now).total_seconds()) <= 2

    pinned = ts(set_clock("2026-11-12T15:00:00Z"))
    msg = ws_wait_for(lead_ws, lambda m: m["type"] == "time_sync", SYNC_BUDGET_S, "time_sync after set")
    assert abs((ts(msg["server_now"]) - pinned).total_seconds()) <= 2


def test_API_51_ping_pong(as_user: AsUser, sockets) -> None:
    ws, _ = sockets.open(LEAD, as_user(TM_LEAD))
    ws_drain(ws, quiet=0.2)
    ws.send(json.dumps({"type": "ping"}))
    assert ws_recv_json(ws, timeout=SYNC_BUDGET_S) == {"type": "pong"}
    ws.send(json.dumps({"type": "ping"}))
    assert ws_wait_for(ws, lambda m: m["type"] == "pong", SYNC_BUDGET_S, "second pong") == {"type": "pong"}
