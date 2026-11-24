"""Role rules enforced on the server: API-02, 15, 17, 18, 19b, 23 (AUTH-4, MT-2, MT-4, MT-8, INT-10)."""

from __future__ import annotations

import json

import httpx
import psycopg
import pytest

from .helpers import (
    ADMIN,
    DATABASE_URL,
    ENDPOINTS_BY_NAME,
    LEAD,
    LEAD_MEETING_PATHS,
    OBS_LEAD,
    TM_LEAD,
    TM_LEAD_2,
    TM_LEAD_3,
    WRITE_ENDPOINTS,
    AsUser,
    advance,
    assert_error,
    get_ok,
    join,
    meeting_state,
    mt_path,
    rate,
    start_meeting,
    strip_volatile,
    team_snapshot,
    to_conclude,
    ws_assert_silent,
    ws_wait_for,
)

pytestmark = pytest.mark.api

# Observer u5 targets: an off-track cell without an Issue (m3 / Nov 2), unsolved i1, i3, overdue t31.
OBSERVER_IDS = {"t": LEAD, "m": "m3", "w": "2026-11-02", "i": "i1", "td": "t31", "owner": TM_LEAD}
MEETING_SECTION_FOR = {"meeting_advance": "scorecard", "meeting_rating": "conclude", "meeting_end": "ids"}


def _lead_state(reader: httpx.Client) -> dict:
    return team_snapshot(reader, LEAD, LEAD_MEETING_PATHS)


# ---------------------------------------------------------------------------
# API-02: every write endpoint as Observer u5 -> 403, nothing changes
# ---------------------------------------------------------------------------
REFUSED_FOR_OBSERVER = [e for e in WRITE_ENDPOINTS if e.name != "meeting_join"]
# Guard: the parametrized API-02 must never silently shrink below every write endpoint in contracts.md.
assert {e.name for e in REFUSED_FOR_OBSERVER} == {
    "score_put",
    "make_issue",
    "issue_create",
    "issue_priority",
    "issue_solve",
    "issue_add_todo",
    "todo_done",
    "meeting_start",
    "meeting_advance",
    "meeting_rating",
    "meeting_end",
}, "API-02 endpoint table out of sync with contracts.md"
assert ENDPOINTS_BY_NAME["meeting_join"].write


@pytest.mark.parametrize("endpoint", REFUSED_FOR_OBSERVER, ids=lambda e: e.name)
def test_API_02_observer_write_is_403_and_changes_nothing(as_user: AsUser, endpoint) -> None:
    reader = as_user(TM_LEAD)
    ids = dict(OBSERVER_IDS)
    if endpoint.name in MEETING_SECTION_FOR:
        state = start_meeting(reader)
        ids["mt"] = state["id"]
        observer = as_user(OBS_LEAD)
        join(observer, state["id"])
        if MEETING_SECTION_FOR[endpoint.name] == "conclude":
            to_conclude(reader, state["id"])
        elif MEETING_SECTION_FOR[endpoint.name] == "ids":
            advance(reader, state["id"], "scorecard")
    else:
        observer = as_user(OBS_LEAD)
    before = _lead_state(reader)

    r = endpoint.call(observer, ids)

    assert_error(r, 403, "forbidden")
    assert _lead_state(reader) == before


def test_API_02_observer_undo_done_is_403(as_user: AsUser) -> None:
    reader = as_user(TM_LEAD)
    before = _lead_state(reader)
    r = as_user(OBS_LEAD).patch("/api/teams/team_lead/todos/t20", json={"done": False})
    assert_error(r, 403, "forbidden")
    after = _lead_state(reader)
    assert after == before
    t20 = [t for t in after["/api/teams/team_lead/todos"]["todos"] if t["id"] == "t20"][0]
    assert t20["done_at"] == "2026-11-03T20:00:00Z"


def test_API_02_observer_make_it_an_issue_on_existing_issue_cell_is_403(as_user: AsUser) -> None:
    reader = as_user(TM_LEAD)
    before = _lead_state(reader)
    r = as_user(OBS_LEAD).post("/api/teams/team_lead/measurables/m1/scores/2026-11-02/issue")
    assert_error(r, 403, "forbidden")
    assert _lead_state(reader) == before


def test_API_02_observer_clear_priority_and_clear_score_are_403(as_user: AsUser) -> None:
    reader = as_user(TM_LEAD)
    before = _lead_state(reader)
    observer = as_user(OBS_LEAD)
    assert_error(observer.patch("/api/teams/team_lead/issues/i2", json={"priority": None}), 403, "forbidden")
    assert_error(
        observer.put("/api/teams/team_lead/measurables/m5/scores/2026-11-09", json={"value": None}),
        403,
        "forbidden",
    )
    assert _lead_state(reader) == before


def test_API_02_observer_can_still_read_and_join(as_user: AsUser) -> None:
    """Positive control: the 403s above are about writing, not about access (MT-3)."""
    observer = as_user(OBS_LEAD)
    assert len(get_ok(observer, "/api/teams/team_lead/scorecard")["measurables"]) == 5
    state = start_meeting(as_user(TM_LEAD))
    joined = join(observer, state["id"])
    assert [a["id"] for a in joined["attendees"]] == [TM_LEAD, OBS_LEAD]


# ---------------------------------------------------------------------------
# API-17: only the facilitator advances or ends
# ---------------------------------------------------------------------------
def test_API_17_non_facilitator_cannot_advance_or_end(as_user: AsUser) -> None:
    facilitator = as_user(TM_LEAD)
    state = start_meeting(facilitator)
    mt = state["id"]
    blake, admin, dana = as_user(TM_LEAD_2), as_user(ADMIN), as_user(TM_LEAD_3)
    join(blake, mt)
    join(admin, mt)  # u1 is an attending Admin but not the facilitator; u4 has not joined
    before = strip_volatile(meeting_state(facilitator, mt))

    for client in (blake, admin, dana):
        assert_error(
            client.post(mt_path(LEAD, mt, "/advance"), json={"from_section": "scorecard"}), 403, "forbidden"
        )
        assert_error(client.post(mt_path(LEAD, mt, "/end")), 403, "forbidden")

    after = meeting_state(facilitator, mt)
    assert strip_volatile(after) == before
    assert after["status"] == "active" and after["section"] == "scorecard" and after["ended_at"] is None
    # the facilitator still can
    assert advance(facilitator, mt, "scorecard")["section"] == "ids"


def test_API_17_non_facilitator_cannot_end_in_conclude(as_user: AsUser) -> None:
    facilitator = as_user(TM_LEAD)
    mt = start_meeting(facilitator)["id"]
    blake = as_user(TM_LEAD_2)
    join(blake, mt)
    to_conclude(facilitator, mt)
    assert_error(blake.post(mt_path(LEAD, mt, "/end")), 403, "forbidden")
    assert_error(as_user(ADMIN).post(mt_path(LEAD, mt, "/end")), 403, "forbidden")
    assert meeting_state(facilitator, mt)["status"] == "active"
    assert get_ok(facilitator, "/api/teams/team_lead/meetings/active")["meeting"]["id"] == mt


def test_API_15_observer_facilitator_cannot_advance_or_end(as_user: AsUser) -> None:
    """Advance and end check the role too, not only the facilitator (defence in depth)."""
    casey, olive = as_user(TM_LEAD), as_user(OBS_LEAD)
    meeting_id = start_meeting(casey)["id"]
    join(olive, meeting_id)
    forge = "UPDATE meetings SET facilitator_id = %s WHERE id = %s"
    # The database refuses an Observer facilitator (DB-22c) ...
    with psycopg.connect(DATABASE_URL) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(forge, (OBS_LEAD, meeting_id))
    with psycopg.connect(DATABASE_URL) as conn:  # ... so forge it with the trigger off for this statement
        conn.execute("ALTER TABLE meetings DISABLE TRIGGER trg_meetings_facilitator_can_write")
        conn.execute(forge, (OBS_LEAD, meeting_id))
        conn.execute("ALTER TABLE meetings ENABLE TRIGGER trg_meetings_facilitator_can_write")
    before = meeting_state(casey, meeting_id)
    r = olive.post(mt_path(LEAD, meeting_id, "/advance"), json={"from_section": "scorecard"})
    assert_error(r, 403, "forbidden")
    assert_error(olive.post(mt_path(LEAD, meeting_id, "/end")), 403, "forbidden")
    after = meeting_state(casey, meeting_id)
    assert (
        (after["status"], after["section"])
        == (before["status"], before["section"])
        == ("active", "scorecard")
    )


# ---------------------------------------------------------------------------
# API-18: an Observer cannot start or rate
# ---------------------------------------------------------------------------
def test_API_18_observer_cannot_start_meeting(as_user: AsUser) -> None:
    assert_error(as_user(OBS_LEAD).post("/api/teams/team_lead/meetings"), 403, "forbidden")
    assert get_ok(as_user(TM_LEAD), "/api/teams/team_lead/meetings/active") == {"meeting": None}
    assert_error(as_user("u7").post("/api/teams/team_sales/meetings"), 403, "forbidden")
    assert get_ok(as_user(ADMIN), "/api/teams/team_sales/meetings/active") == {"meeting": None}


def test_API_18_attending_observer_cannot_rate_in_conclude(as_user: AsUser) -> None:
    facilitator = as_user(TM_LEAD)
    mt = start_meeting(facilitator)["id"]
    observer = as_user(OBS_LEAD)
    join(observer, mt)
    to_conclude(facilitator, mt)
    for rating in (8, 1, 10):
        assert_error(observer.put(mt_path(LEAD, mt, "/rating"), json={"rating": rating}), 403, "forbidden")
    state = meeting_state(facilitator, mt)
    assert state["ratings"] == [] and state["average_rating"] is None


# ---------------------------------------------------------------------------
# API-19b: a Team Member of the team who has not joined cannot rate
# ---------------------------------------------------------------------------
def test_API_19b_team_member_not_attending_cannot_rate(as_user: AsUser) -> None:
    facilitator = as_user(TM_LEAD)
    mt = start_meeting(facilitator)["id"]
    to_conclude(facilitator, mt)
    dana = as_user(TM_LEAD_3)
    assert_error(dana.put(mt_path(LEAD, mt, "/rating"), json={"rating": 9}), 403, "forbidden")
    admin = as_user(ADMIN)
    assert_error(admin.put(mt_path(LEAD, mt, "/rating"), json={"rating": 9}), 403, "forbidden")
    state = meeting_state(facilitator, mt)
    assert state["ratings"] == [] and state["average_rating"] is None
    assert [a["id"] for a in state["attendees"]] == [TM_LEAD]
    # positive control: after joining, the same user may rate
    join(dana, mt)
    assert rate(dana, mt, 9)["ratings"] == [{"user_id": TM_LEAD_3, "rating": 9}]


# ---------------------------------------------------------------------------
# API-23: clients cannot drive the meeting over the socket; stale/replayed REST advances are refused
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "message",
    [
        {"type": "advance", "from_section": "scorecard"},
        {"type": "end"},
        {"type": "rating", "rating": 10},
        {"type": "meeting", "meeting": {"section": "conclude"}},
        {"type": "join"},
    ],
    ids=lambda m: m["type"],
)
def test_API_23_ws_client_messages_are_unsupported_and_change_nothing(
    as_user: AsUser, sockets, message: dict
) -> None:
    facilitator = as_user(TM_LEAD)
    mt = start_meeting(facilitator)["id"]
    blake = as_user(TM_LEAD_2)
    join(blake, mt)
    before = strip_volatile(meeting_state(facilitator, mt))

    for client in (blake, facilitator):  # neither the follower nor the facilitator can act over WS
        ws, _ = sockets.open(LEAD, client)
        ws.send(json.dumps(message))
        err = ws_wait_for(ws, lambda m: m["type"] == "error", 1.0, "error reply")
        assert err == {"type": "error", "code": "unsupported"}
        ws_assert_silent(ws, lambda m: m["type"] == "meeting", 0.5, "meeting change caused by a WS message")

    after = meeting_state(facilitator, mt)
    assert strip_volatile(after) == before
    assert after["section"] == "scorecard" and after["status"] == "active" and after["ratings"] == []


def test_API_23_ws_non_json_message_is_unsupported(as_user: AsUser, sockets) -> None:
    facilitator = as_user(TM_LEAD)
    mt = start_meeting(facilitator)["id"]
    before = strip_volatile(meeting_state(facilitator, mt))
    ws, _ = sockets.open(LEAD, as_user(TM_LEAD_2))
    ws.send("advance please")
    err = ws_wait_for(ws, lambda m: m["type"] == "error", 1.0, "error reply")
    assert err == {"type": "error", "code": "unsupported"}
    assert strip_volatile(meeting_state(facilitator, mt)) == before


def test_API_23_stale_or_replayed_advance_is_409(as_user: AsUser) -> None:
    facilitator = as_user(TM_LEAD)
    mt = start_meeting(facilitator)["id"]
    ids_state = advance(facilitator, mt, "scorecard")
    assert ids_state["section"] == "ids"

    # replay of the same advance (e.g. a double click or a retried request)
    body = assert_error(
        facilitator.post(mt_path(LEAD, mt, "/advance"), json={"from_section": "scorecard"}), 409, "conflict"
    )
    assert body["error"]["code"] == "conflict"
    # from a section that is not current yet
    assert_error(
        facilitator.post(mt_path(LEAD, mt, "/advance"), json={"from_section": "conclude"}), 409, "conflict"
    )
    after = meeting_state(facilitator, mt)
    assert after["section"] == "ids"
    assert after["section_started_at"] == ids_state["section_started_at"]

    conclude = advance(facilitator, mt, "ids")
    assert conclude["section"] == "conclude"
    # there is nothing after Conclude: ending is a separate action
    assert_error(
        facilitator.post(mt_path(LEAD, mt, "/advance"), json={"from_section": "conclude"}), 409, "conflict"
    )
    final = meeting_state(facilitator, mt)
    assert final["section"] == "conclude" and final["status"] == "active"


def test_API_23_advance_with_invalid_section_is_422(as_user: AsUser) -> None:
    facilitator = as_user(TM_LEAD)
    mt = start_meeting(facilitator)["id"]
    for body in ({"from_section": "rocks"}, {}, {"from_section": 1}):
        assert_error(facilitator.post(mt_path(LEAD, mt, "/advance"), json=body), 422, "validation_error")
    assert meeting_state(facilitator, mt)["section"] == "scorecard"
