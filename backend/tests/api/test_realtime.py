"""Real-time channel at API level: API-48..API-51 (handshake rules are API-22, client messages API-23).

API-26b a revoked session's sockets close with 4401 (sign-out, signing in again) AUTH-1
API-48  hello snapshot on connect and on reconnect; the test reset closes every socket MT-7, INT-4
API-49  meeting broadcasts within 1 s, only to the same team ...... MT-6, AUTH-3
API-50  invalidate per resource within 1 s, only to the same team . MT-6, AUTH-3, SC-2, IS-*, TD-3
API-51  time_sync after a test clock change; ping / pong ......... INT-4, MT-5
"""

from __future__ import annotations

import json
import threading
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
    AsUser,
    advance,
    advance_clock,
    assert_timer_consistent,
    end,
    get_ok,
    is_team_event,
    join,
    meeting_state,
    mt_path,
    rate,
    reset_stack,
    server_ts,
    set_clock,
    start_meeting,
    strip_volatile,
    to_conclude,
    ts,
    ws_assert_silent,
    ws_close_code,
    ws_drain,
    ws_kill_transport,
    ws_recv_json,
    ws_wait_for,
)

pytestmark = pytest.mark.api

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
    clock = server_ts(casey.get("/api/clock").json()["now"])
    _, hello = sockets.open(LEAD, casey)
    assert hello["meeting"] is None
    assert clock <= server_ts(hello["server_now"]) <= clock + timedelta(seconds=15)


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
    assert abs((server_ts(hello2["server_now"]) - server_ts(m["server_now"])).total_seconds()) <= 1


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


def test_API_48_test_reset_closes_every_socket(as_user: AsUser, sockets) -> None:
    """The test reset clears every session, so it closes every open socket with 4401."""
    ws, _ = sockets.open(LEAD, as_user(TM_LEAD))
    ws_drain(ws, quiet=0.2)
    reset_stack()
    assert ws_close_code(ws) == 4401


# ---------------------------------------------------------------------------
# API-26b: a revoked session stops receiving team data at once, not only on its next REST call
# ---------------------------------------------------------------------------
def test_API_26b_sign_out_closes_that_sessions_sockets(as_user: AsUser, sockets) -> None:
    casey, blake = as_user(TM_LEAD), as_user(TM_LEAD_2)
    casey_ws, _ = sockets.open(LEAD, casey)
    blake_ws, _ = sockets.open(LEAD, blake)
    ws_drain(casey_ws, quiet=0.2)
    assert casey.delete("/api/session").status_code == 204
    assert ws_close_code(casey_ws) == 4401
    # another user's socket is untouched and still receives team messages
    r = blake.post("/api/teams/team_lead/issues", json={"title": "After a sign-out"})
    assert r.status_code == 201, r.text
    msgs = ws_drain(blake_ws, quiet=0.5)
    assert any(m["type"] == "invalidate" and "issues" in m["resources"] for m in msgs), msgs


def test_API_26b_signing_in_again_closes_the_old_sessions_socket(as_user: AsUser, sockets) -> None:
    casey = as_user(TM_LEAD)
    old_ws, _ = sockets.open(LEAD, casey)
    ws_drain(old_ws, quiet=0.2)
    old_cookie = casey.cookies["l10_session"]
    r = casey.post("/api/session", json={"user_id": TM_LEAD_2})  # same jar: the old cookie is sent
    assert r.status_code == 200, r.text
    assert casey.cookies["l10_session"] != old_cookie
    assert ws_close_code(old_ws) == 4401
    new_ws, hello = sockets.open(LEAD, casey)  # the new session's socket works
    assert hello["type"] == "hello"
    started = start_meeting(casey)  # now as u2 (Blake), a Leadership Team Member
    assert started["facilitator"]["id"] == TM_LEAD_2
    msgs = ws_drain(new_ws, quiet=0.5)
    assert any(m["type"] == "meeting" and m["meeting"]["id"] == started["id"] for m in msgs), msgs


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


def test_API_49b_conclude_stays_live_when_data_changes(as_user: AsUser, sockets) -> None:
    """contracts.md section 4: a data change that alters the active meeting's todos_created or
    issues_solved also sends a `meeting` message, so Conclude updates without a refresh."""
    casey, blake = as_user(TM_LEAD), as_user(TM_LEAD_2)
    mt = start_meeting(casey)["id"]
    join(blake, mt)
    to_conclude(casey, mt)
    f_ws, _ = sockets.open(LEAD, casey)
    ws_drain(f_ws, quiet=0.2)

    r = blake.post("/api/teams/team_lead/issues/i3/todos", json={"title": "Live to-do", "owner_id": TM_LEAD})
    assert r.status_code == 201, r.text
    todo_id = r.json()["id"]
    msg = ws_wait_for(
        f_ws,
        meeting_msg(mt, lambda m: todo_id in [t["id"] for t in m["todos_created"]]),
        SYNC_BUDGET_S,
        "meeting message with the new To-Do",
    )
    assert [t for t in msg["meeting"]["todos_created"] if t["id"] == todo_id][0]["source_issue"]["id"] == "i3"

    r = blake.post("/api/teams/team_lead/issues/i1/solve", json={"note": "Solved in Conclude"})
    assert r.status_code == 200, r.text
    msg = ws_wait_for(
        f_ws,
        meeting_msg(mt, lambda m: "i1" in [i["id"] for i in m["issues_solved"]]),
        SYNC_BUDGET_S,
        "meeting message with the solved Issue",
    )
    m = msg["meeting"]
    assert todo_id in [t["id"] for t in m["todos_created"]], "earlier change still included"
    assert [i for i in m["issues_solved"] if i["id"] == "i1"][0]["resolution_note"] == "Solved in Conclude"
    assert m["section"] == "conclude" and m["status"] == "active"


def test_API_49c_a_dead_socket_does_not_block_the_others(as_user: AsUser, sockets) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    socks = []
    for user_id in (TM_LEAD_2, OBS_LEAD, ADMIN):
        c = as_user(user_id)
        join(c, mt)
        ws, _ = sockets.open(LEAD, c)
        socks.append(ws)
    for ws in socks:
        ws_drain(ws, quiet=0.2)
    dead, alive = socks[0], socks[1:]
    ws_kill_transport(dead)  # no close frame: the server finds out only when it writes

    for from_section, to_section in (("scorecard", "ids"), ("ids", "conclude")):
        advance(casey, mt, from_section)
        for ws in alive:
            ws_wait_for(
                ws,
                meeting_msg(mt, lambda m, s=to_section: m["section"] == s),
                SYNC_BUDGET_S,
                f"advance to {to_section} on a live socket after a peer died",
            )
    # and a data change still reaches the live sockets
    r = as_user(TM_LEAD_2).post("/api/teams/team_lead/issues", json={"title": "After the drop"})
    assert r.status_code == 201, r.text
    for ws in alive:
        ws_wait_for(ws, invalidates("issues"), SYNC_BUDGET_S, "invalidate after a peer died")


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


# API-50b: every message is sent after the commit. A client that refetches as soon as the message
# arrives already sees the change. The write runs on a thread so the GET can race the HTTP response.
CHANGE_VISIBLE: dict[str, tuple[str, Callable[[Any], bool]]] = {
    "score": (
        "/api/teams/team_lead/scorecard",
        lambda sc: (
            [
                c["value"]
                for m in sc["measurables"]
                if m["id"] == "m1"
                for c in m["cells"]
                if c["week_start"] == "2026-11-09"
            ]
            == [12]
        ),
    ),
    "make_issue": (
        "/api/teams/team_lead/issues",
        lambda issues: any(
            i["source"]
            == {"measurable_id": "m3", "measurable_name": "Avg first response", "week_start": "2026-11-02"}
            for i in issues
        ),
    ),
    "create_issue": (
        "/api/teams/team_lead/issues",
        lambda issues: "Realtime probe" in [i["title"] for i in issues],
    ),
    "priority": (
        "/api/teams/team_lead/issues",
        lambda issues: [i["priority"] for i in issues if i["id"] == "i4"] == [5],
    ),
    "add_todo": (
        "/api/teams/team_lead/todos",
        lambda body: "RT to-do" in [t["title"] for t in body["todos"]],
    ),
    "solve": (
        "/api/teams/team_lead/issues?status=solved",
        lambda issues: [i["resolution_note"] for i in issues if i["id"] == "i1"] == ["Solved live"],
    ),
    "todo_done": (
        "/api/teams/team_lead/todos",
        lambda body: [t["done_at"] is not None for t in body["todos"] if t["id"] == "t31"] == [True],
    ),
    "todo_undo": (
        "/api/teams/team_lead/todos",
        lambda body: [t["done_at"] for t in body["todos"] if t["id"] == "t20"] == [None],
    ),
}
assert set(CHANGE_VISIBLE) == {c[0] for c in LEAD_CHANGES}


class _Background:
    """Runs one request on a thread; `result()` joins it and returns the response."""

    def __init__(self, fn: Callable[[], httpx.Response]):
        self._out: list[Any] = []
        self._thread = threading.Thread(target=lambda: self._out.append(_capture(fn)), daemon=True)
        self._thread.start()

    def result(self, timeout: float = 15.0) -> httpx.Response:
        self._thread.join(timeout)
        assert self._out, "the background request did not finish"
        value = self._out[0]
        if isinstance(value, BaseException):
            raise value
        return value


def _capture(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - re-raised in result()
        return exc


@pytest.mark.parametrize(
    ("name", "method", "path", "body", "resource"), LEAD_CHANGES, ids=[c[0] for c in LEAD_CHANGES]
)
def test_API_50b_invalidate_is_sent_after_commit(
    as_user: AsUser, sockets, name: str, method: str, path: str, body: dict | None, resource: str
) -> None:
    blake, reader = as_user(TM_LEAD_2), as_user(OBS_LEAD)
    ws, _ = sockets.open(LEAD, as_user(TM_LEAD))
    ws_drain(ws, quiet=0.2)
    read_path, visible = CHANGE_VISIBLE[name]
    assert not visible(get_ok(reader, read_path)), f"precondition: {name} is not visible yet"

    kwargs = {} if body is None else {"json": body}
    write = _Background(lambda: blake.request(method, path, **kwargs))
    ws_wait_for(ws, invalidates(resource), 3.0, f"invalidate {resource} after {name}")
    seen = get_ok(reader, read_path)  # immediately, possibly before the write's response is back
    r = write.result()
    assert r.status_code in (200, 201), f"{name}: {r.status_code} {r.text}"
    assert visible(seen), f"{name}: the invalidate arrived before the change was readable: {seen}"


MEETING_STEPS = ["start", "join", "advance_ids", "advance_conclude", "rating", "end"]


def test_API_50b_meeting_message_is_sent_after_commit(as_user: AsUser, sockets) -> None:
    casey, blake, reader = as_user(TM_LEAD), as_user(TM_LEAD_2), as_user(OBS_LEAD)
    ws, _ = sockets.open(LEAD, reader)
    ws_drain(ws, quiet=0.2)
    mt: dict[str, str] = {}

    def state() -> dict:
        return meeting_state(reader, mt["id"])

    steps: list[tuple[str, Callable[[], httpx.Response], Callable[[dict], bool], Callable[[], bool]]] = [
        (
            "start",
            lambda: casey.post("/api/teams/team_lead/meetings"),
            lambda m: m["status"] == "active",
            lambda: (
                (get_ok(reader, "/api/teams/team_lead/meetings/active")["meeting"] or {}).get("id")
                == mt.get("id")
            ),
        ),
        (
            "join",
            lambda: blake.post(mt_path(LEAD, mt["id"], "/join")),
            lambda m: TM_LEAD_2 in [a["id"] for a in m["attendees"]],
            lambda: [a["id"] for a in state()["attendees"]] == [TM_LEAD_2, TM_LEAD],
        ),
        (
            "advance_ids",
            lambda: casey.post(mt_path(LEAD, mt["id"], "/advance"), json={"from_section": "scorecard"}),
            lambda m: m["section"] == "ids",
            lambda: state()["section"] == "ids",
        ),
        (
            "advance_conclude",
            lambda: casey.post(mt_path(LEAD, mt["id"], "/advance"), json={"from_section": "ids"}),
            lambda m: m["section"] == "conclude",
            lambda: state()["section"] == "conclude",
        ),
        (
            "rating",
            lambda: blake.put(mt_path(LEAD, mt["id"], "/rating"), json={"rating": 7}),
            lambda m: m["ratings"] == [{"user_id": TM_LEAD_2, "rating": 7}],
            lambda: state()["ratings"] == [{"user_id": TM_LEAD_2, "rating": 7}],
        ),
        (
            "end",
            lambda: casey.post(mt_path(LEAD, mt["id"], "/end")),
            lambda m: m["status"] == "ended",
            lambda: (
                state()["status"] == "ended"
                and get_ok(reader, "/api/teams/team_lead/meetings/active") == {"meeting": None}
                and reader.get(mt_path(LEAD, mt["id"], "/summary")).status_code == 200
            ),
        ),
    ]
    assert [s[0] for s in steps] == MEETING_STEPS

    for name, call, matches, visible in steps:
        write = _Background(call)
        msg = ws_wait_for(
            ws,
            lambda m, matches=matches: m["type"] == "meeting" and matches(m["meeting"]),
            3.0,
            f"meeting message for {name}",
        )
        mt.setdefault("id", msg["meeting"]["id"])
        assert msg["meeting"]["id"] == mt["id"]
        ok = visible()  # immediately, possibly before the write's response is back
        r = write.result()
        assert r.status_code in (200, 201), f"{name}: {r.status_code} {r.text}"
        assert ok, f"{name}: the meeting message arrived before the change was readable"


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
        assert abs((server_ts(msg["server_now"]) - now).total_seconds()) <= 2

    pinned = ts(set_clock("2026-11-12T15:00:00Z"))
    msg = ws_wait_for(lead_ws, lambda m: m["type"] == "time_sync", SYNC_BUDGET_S, "time_sync after set")
    assert abs((server_ts(msg["server_now"]) - pinned).total_seconds()) <= 2


def test_API_51_ping_pong(as_user: AsUser, sockets) -> None:
    ws, _ = sockets.open(LEAD, as_user(TM_LEAD))
    ws_drain(ws, quiet=0.2)
    ws.send(json.dumps({"type": "ping"}))
    assert ws_recv_json(ws, timeout=SYNC_BUDGET_S) == {"type": "pong"}
    ws.send(json.dumps({"type": "ping"}))
    assert ws_wait_for(ws, lambda m: m["type"] == "pong", SYNC_BUDGET_S, "second pong") == {"type": "pong"}
