"""Meetings: API-15, 16, 19, 20, 21 (MT-2, MT-5, MT-8, MT-9, RULE-7, INT-3, INT-4, INT-10, INT-11)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import httpx
import pytest

from .helpers import (
    ADMIN,
    ISSUES,
    LEAD,
    MEASURABLES,
    MEETINGS,
    OBS_LEAD,
    SEED,
    SUMMARY_KEYS,
    TM_LEAD,
    TM_LEAD_2,
    TM_LEAD_3,
    TODOS,
    USERS,
    advance,
    advance_clock,
    assert_between,
    assert_error,
    assert_timer_consistent,
    end,
    expected_average,
    get_ok,
    join,
    meeting_state,
    mt_path,
    oracle,
    oracle_report,
    pick,
    rate,
    reset_stack,
    run_concurrently,
    server_now,
    server_ts,
    start_meeting,
    to_conclude,
    ts,
    user_ref,
)

pytestmark = pytest.mark.api

AsUser = Callable[[str], httpx.Client]


# ---------------------------------------------------------------------------
# API-15: start makes the caller facilitator; a second start is 409 with the active id (INT-11)
# ---------------------------------------------------------------------------
def test_API_15_start_makes_caller_facilitator(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    t0 = server_now()
    state = start_meeting(casey)
    t1 = server_now()
    assert state["team_id"] == LEAD
    assert state["status"] == "active"
    assert state["facilitator"] == user_ref(TM_LEAD)
    assert state["attendees"] == [{"id": TM_LEAD, "name": "Casey Cho", "role": "team_member"}]
    assert state["section"] == "scorecard"
    assert state["ended_at"] is None
    assert_between(state["started_at"], t0, t1)
    active = get_ok(casey, "/api/teams/team_lead/meetings/active")["meeting"]
    assert active["id"] == state["id"] and active["facilitator"] == user_ref(TM_LEAD)


@pytest.mark.parametrize(
    "second", [TM_LEAD_2, ADMIN, TM_LEAD], ids=["team_member_u2", "admin_u1", "same_user"]
)
def test_API_15_second_start_is_409_with_active_meeting_id(as_user: AsUser, second: str) -> None:
    casey = as_user(TM_LEAD)
    first = start_meeting(casey)
    client = casey if second == TM_LEAD else as_user(second)
    body = assert_error(client.post("/api/teams/team_lead/meetings"), 409, "conflict")
    assert body["error"]["details"] == {"meeting_id": first["id"]}
    active = get_ok(casey, "/api/teams/team_lead/meetings/active")["meeting"]
    assert active["id"] == first["id"]
    assert active["facilitator"] == user_ref(TM_LEAD), "the second start must not take over"
    assert [a["id"] for a in active["attendees"]] == [TM_LEAD]


def test_API_15_active_meeting_in_one_team_does_not_block_another(as_user: AsUser) -> None:
    start_meeting(as_user(TM_LEAD), LEAD)
    sales = start_meeting(as_user("u6"), "team_sales")
    assert sales["team_id"] == "team_sales" and sales["facilitator"] == user_ref("u6")


# ---------------------------------------------------------------------------
# API-16: 10 concurrent starts -> exactly one active meeting
# ---------------------------------------------------------------------------
def test_API_16_concurrent_starts_create_exactly_one_meeting(as_user: AsUser) -> None:
    users = [ADMIN, TM_LEAD_2, TM_LEAD, TM_LEAD_3]
    caller_of = [users[k % len(users)] for k in range(10)]
    clients = [as_user(u) for u in caller_of]

    responses = run_concurrently([lambda c=c: c.post("/api/teams/team_lead/meetings") for c in clients])

    statuses = [r.status_code for r in responses]
    assert statuses.count(201) == 1, (
        f"exactly one start may succeed: {[(r.status_code, r.text) for r in responses]}"
    )
    assert statuses.count(409) == 9, statuses
    winner = statuses.index(201)
    meeting = responses[winner].json()
    assert meeting["facilitator"] == user_ref(caller_of[winner])
    for k, r in enumerate(responses):
        if k != winner:
            assert r.json()["error"]["code"] == "conflict"
            assert r.json()["error"]["details"] == {"meeting_id": meeting["id"]}
    active = get_ok(clients[0], "/api/teams/team_lead/meetings/active")["meeting"]
    assert active["id"] == meeting["id"]
    assert [a["id"] for a in active["attendees"]] == [caller_of[winner]]


# ---------------------------------------------------------------------------
# API-16b..e: every meeting state change is safe under 10 identical concurrent requests (contracts.md 1)
# ---------------------------------------------------------------------------
N_CONCURRENT = 10


def _no_500(responses: list[httpx.Response]) -> list[int]:
    statuses = [r.status_code for r in responses]
    assert all(s < 500 for s in statuses), [(r.status_code, r.text) for r in responses]
    return statuses


def test_API_16b_concurrent_identical_advances_exactly_one_wins(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    clients = [as_user(TM_LEAD) for _ in range(N_CONCURRENT)]  # the facilitator on several devices
    path = mt_path(LEAD, mt, "/advance")

    responses = run_concurrently(
        [lambda c=c: c.post(path, json={"from_section": "scorecard"}) for c in clients]
    )

    statuses = _no_500(responses)
    assert statuses.count(200) == 1, [(r.status_code, r.text) for r in responses]
    assert statuses.count(409) == N_CONCURRENT - 1, statuses
    for r in responses:
        if r.status_code == 409:
            assert_error(r, 409, "conflict")
    winner = responses[statuses.index(200)].json()
    state = meeting_state(casey, mt)
    assert state["section"] == "ids", "advanced exactly once, not to Conclude"
    assert state["section_started_at"] == winner["section_started_at"]


def test_API_16c_concurrent_ratings_by_one_user_keep_one_row(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    to_conclude(casey, mt)
    clients = [as_user(TM_LEAD) for _ in range(N_CONCURRENT)]
    path = mt_path(LEAD, mt, "/rating")

    responses = run_concurrently(
        [lambda c=c, v=v: c.put(path, json={"rating": v}) for v, c in enumerate(clients, start=1)]
    )

    statuses = _no_500(responses)
    assert statuses == [200] * N_CONCURRENT, [(r.status_code, r.text) for r in responses]
    state = meeting_state(casey, mt)
    assert len(state["ratings"]) == 1, f"one rating per (meeting, user): {state['ratings']}"
    kept = state["ratings"][0]
    assert kept["user_id"] == TM_LEAD and kept["rating"] in range(1, N_CONCURRENT + 1), kept
    assert state["average_rating"] == float(kept["rating"])


def test_API_16d_concurrent_joins_by_one_user_add_one_attendee(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    path = mt_path(LEAD, mt, "/join")
    for user_id, expected in ((TM_LEAD_2, [TM_LEAD_2, TM_LEAD]), (TM_LEAD, [TM_LEAD_2, TM_LEAD])):
        clients = [as_user(user_id) for _ in range(N_CONCURRENT)]
        responses = run_concurrently([lambda c=c: c.post(path) for c in clients])
        statuses = _no_500(responses)
        assert statuses == [200] * N_CONCURRENT, [(r.status_code, r.text) for r in responses]
        assert [a["id"] for a in meeting_state(casey, mt)["attendees"]] == expected, user_id
    # a third wave for a user who already joined changes nothing
    clients = [as_user(TM_LEAD_2) for _ in range(N_CONCURRENT)]
    _no_500(run_concurrently([lambda c=c: c.post(path) for c in clients]))
    assert [a["id"] for a in meeting_state(casey, mt)["attendees"]] == [TM_LEAD_2, TM_LEAD]


def test_API_16e_concurrent_solves_exactly_one_wins_and_its_note_is_kept(as_user: AsUser) -> None:
    users = [ADMIN, TM_LEAD_2, TM_LEAD, TM_LEAD_3]
    clients = [as_user(users[k % len(users)]) for k in range(N_CONCURRENT)]
    notes = [f"Concurrent note {k}" for k in range(N_CONCURRENT)]
    path = "/api/teams/team_lead/issues/i1/solve"

    responses = run_concurrently(
        [lambda c=c, n=n: c.post(path, json={"note": n}) for c, n in zip(clients, notes, strict=True)]
    )

    statuses = _no_500(responses)
    assert statuses.count(200) == 1, [(r.status_code, r.text) for r in responses]
    assert statuses.count(409) == N_CONCURRENT - 1, statuses
    for r in responses:
        if r.status_code == 409:
            assert_error(r, 409, "conflict")
    k = statuses.index(200)
    winner = responses[k].json()
    assert winner["id"] == "i1" and winner["resolution_note"] == notes[k]
    solved = get_ok(clients[0], "/api/teams/team_lead/issues?status=solved")
    assert [i["id"] for i in solved] == ["i1", "i6", "i7"]
    assert solved[0]["resolution_note"] == notes[k], "the winner's note is the one stored"
    assert solved[0]["solved_at"] == winner["solved_at"]
    assert "i1" not in [i["id"] for i in get_ok(clients[0], "/api/teams/team_lead/issues")]


# ---------------------------------------------------------------------------
# API-19: rating rules (only in Conclude, 1..10, last value kept, not after end)
# ---------------------------------------------------------------------------
def test_API_19_rating_outside_conclude_is_409(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    assert_error(casey.put(mt_path(LEAD, mt, "/rating"), json={"rating": 8}), 409, "conflict")
    advance(casey, mt, "scorecard")
    assert_error(casey.put(mt_path(LEAD, mt, "/rating"), json={"rating": 8}), 409, "conflict")
    state = meeting_state(casey, mt)
    assert state["ratings"] == [] and state["average_rating"] is None


@pytest.mark.parametrize("bad", [0, 11, -1, "x", 7.5, None])
def test_API_19_rating_out_of_range_is_422(as_user: AsUser, bad: object) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    to_conclude(casey, mt)
    assert_error(casey.put(mt_path(LEAD, mt, "/rating"), json={"rating": bad}), 422, "validation_error")
    state = meeting_state(casey, mt)
    assert state["ratings"] == [] and state["average_rating"] is None


def test_API_19_rating_changed_twice_keeps_last_value(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    to_conclude(casey, mt)
    assert rate(casey, mt, 1)["ratings"] == [{"user_id": TM_LEAD, "rating": 1}]
    assert rate(casey, mt, 10)["ratings"] == [{"user_id": TM_LEAD, "rating": 10}]
    final = rate(casey, mt, 6)
    assert final["ratings"] == [{"user_id": TM_LEAD, "rating": 6}], "one rating per (meeting, user)"
    assert final["average_rating"] == 6.0
    assert meeting_state(casey, mt)["ratings"] == [{"user_id": TM_LEAD, "rating": 6}]


def test_API_19_rating_after_meeting_ended_is_409(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    to_conclude(casey, mt)
    rate(casey, mt, 7)
    summary = end(casey, mt)
    assert summary["rating"] == 7.0
    assert_error(casey.put(mt_path(LEAD, mt, "/rating"), json={"rating": 9}), 409, "conflict")
    state = meeting_state(casey, mt)
    assert state["status"] == "ended"
    assert state["ratings"] == [{"user_id": TM_LEAD, "rating": 7}]
    assert get_ok(casey, mt_path(LEAD, mt, "/summary"))["rating"] == 7.0


def test_API_19_seeded_ended_meeting_cannot_be_rated(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    before = get_ok(casey, "/api/teams/team_lead/meetings/mt1/summary")
    assert_error(casey.put("/api/teams/team_lead/meetings/mt1/rating", json={"rating": 10}), 409, "conflict")
    assert get_ok(casey, "/api/teams/team_lead/meetings/mt1/summary") == before


def test_API_19_average_is_half_up_and_excludes_non_raters(as_user: AsUser) -> None:
    """RULE-7 via the API: 8, 8, 9 -> 25/3 = 8.33 -> 8.3; the Observer and a silent member don't count."""
    casey, blake, avery, dana = as_user(TM_LEAD), as_user(TM_LEAD_2), as_user(ADMIN), as_user(TM_LEAD_3)
    mt = start_meeting(casey)["id"]
    for c in (blake, avery, dana, as_user(OBS_LEAD)):
        join(c, mt)
    to_conclude(casey, mt)
    rate(casey, mt, 8)
    rate(blake, mt, 8)
    state = rate(avery, mt, 9)
    assert state["ratings"] == [
        {"user_id": ADMIN, "rating": 9},
        {"user_id": TM_LEAD_2, "rating": 8},
        {"user_id": TM_LEAD, "rating": 8},
    ]
    assert state["average_rating"] == expected_average([8, 8, 9]) == 8.3
    state = rate(avery, mt, 10)  # 26/3 = 8.67 -> 8.7
    assert state["average_rating"] == expected_average([8, 8, 10]) == 8.7
    state = rate(dana, mt, 9)  # 35/4 = 8.75 -> 8.8 (half up, not banker's)
    assert state["average_rating"] == expected_average([8, 8, 10, 9]) == 8.8
    summary = end(casey, mt)
    assert summary["rating"] == 8.8
    assert summary["attendee_ids"] == [ADMIN, TM_LEAD_2, TM_LEAD, TM_LEAD_3, OBS_LEAD]


# ---------------------------------------------------------------------------
# API-20: seeded summaries equal the oracle's meetings block, plus names
# ---------------------------------------------------------------------------
def expected_seeded_summary(meeting_id: str) -> dict:
    block = oracle_report()["teams"][LEAD]["meetings"][meeting_id]
    mt = MEETINGS[meeting_id]
    return {
        "meeting_id": meeting_id,
        "team_id": LEAD,
        "started_at": mt["started_at"],
        "ended_at": mt["ended_at"],
        "scorecard_week": block["scorecard_week"],
        "measurable_status": block["measurable_status"],
        "issues_solved": block["issues_solved"],
        "todos_created": block["todos_created"],
        "attendee_ids": block["attendee_ids"],
        "rating": block["rating"],
        "measurables": [
            {"id": m, "name": MEASURABLES[m]["name"], "status": s}
            for m, s in sorted(block["measurable_status"].items())
        ],
        "issues": [{"id": i, "title": ISSUES[i]["title"]} for i in block["issues_solved"]],
        "todos": [
            {"id": t, "title": TODOS[t]["title"], "owner": user_ref(TODOS[t]["owner_id"])}
            for t in block["todos_created"]
        ],
        "attendees": [{"id": u, "name": USERS[u]["name"]} for u in block["attendee_ids"]],
    }


def _normalize_summary(s: dict) -> dict:
    # Only picks the contract keys. List order IS part of the contract (contracts.md section 4: id lists
    # sorted as plain strings, object lists sorted by id), so nothing is re-sorted here.
    return pick(s, SUMMARY_KEYS)


@pytest.mark.parametrize("meeting_id", ["mt1", "mt2"])
@pytest.mark.parametrize("reader", [TM_LEAD, OBS_LEAD, ADMIN])
def test_API_20_seeded_summary_matches_oracle(as_user: AsUser, meeting_id: str, reader: str) -> None:
    summary = get_ok(as_user(reader), f"/api/teams/team_lead/meetings/{meeting_id}/summary")
    assert _normalize_summary(summary) == expected_seeded_summary(meeting_id)
    assert isinstance(summary["rating"], float | int) and not isinstance(summary["rating"], bool)


def test_API_20_plan_values_mt1_mt2(as_user: AsUser) -> None:
    """The hand-verified values from RT-23 / the seed traps, independent of the oracle code."""
    casey = as_user(TM_LEAD)
    mt1 = get_ok(casey, "/api/teams/team_lead/meetings/mt1/summary")
    mt2 = get_ok(casey, "/api/teams/team_lead/meetings/mt2/summary")
    assert (mt1["scorecard_week"], mt1["issues_solved"], mt1["todos_created"], mt1["rating"]) == (
        "2026-10-19",
        ["i7"],
        ["t20"],
        8.0,
    )
    assert (mt2["scorecard_week"], mt2["issues_solved"], mt2["todos_created"], mt2["rating"]) == (
        "2026-10-26",
        ["i6"],
        ["t30"],
        8.3,
    )
    assert mt1["measurable_status"] == {
        "m1": "on_track",
        "m2": "on_track",
        "m3": "on_track",
        "m4": "on_track",
        "m5": "off_track",
    }
    assert mt2["measurable_status"] == {
        "m1": "off_track",
        "m2": "on_track",
        "m3": "on_track",
        "m4": "off_track",
        "m5": "on_track",
    }
    assert mt1["attendee_ids"] == mt2["attendee_ids"] == ["u1", "u2", "u3", "u4", "u5"]


# ---------------------------------------------------------------------------
# API-21: the server owns the timer; overrun shows over_time and does not auto-advance (INT-4)
# ---------------------------------------------------------------------------
def test_API_21_timer_state_and_overrun(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    t0 = server_now()
    started = start_meeting(casey)
    t1 = server_now()
    assert started["section"] == "scorecard"
    assert started["section_started_at"] == started["started_at"]
    assert_between(started["started_at"], t0, t1)
    assert_between(started["server_now"], t0, t1, parse=server_ts)
    assert started["section_limit_seconds"] == 300
    assert 0 <= started["section_elapsed_seconds"] <= 5
    assert started["over_time"] is False
    assert_timer_consistent(started)

    now = ts(advance_clock(360))
    state = meeting_state(casey, started["id"])
    assert state["section"] == "scorecard", "an overrun section must not auto-advance"
    assert state["section_started_at"] == started["section_started_at"]
    assert state["over_time"] is True
    assert 360 <= state["section_elapsed_seconds"] <= 360 + 15
    assert server_ts(state["server_now"]) >= now
    assert_timer_consistent(state)
    active = get_ok(casey, "/api/teams/team_lead/meetings/active")["meeting"]
    assert active["section"] == "scorecard" and active["over_time"] is True

    # still Scorecard much later, until the facilitator advances
    advance_clock(3600)
    later = meeting_state(casey, started["id"])
    assert later["section"] == "scorecard" and later["over_time"] is True
    assert later["section_elapsed_seconds"] >= 3960
    ids = advance(casey, started["id"], "scorecard")
    assert ids["section"] == "ids" and ids["over_time"] is False
    assert ids["section_elapsed_seconds"] <= 5
    assert ts(ids["section_started_at"]) >= ts(started["section_started_at"]) + timedelta(seconds=3960)
    assert_timer_consistent(ids)


def test_API_21_ended_meeting_reports_ended_at_and_no_live_timer_change(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    t0 = server_now()
    summary = end(casey, mt)
    t1 = server_now()
    assert_between(summary["ended_at"], t0, t1)
    state = meeting_state(casey, mt)
    assert state["status"] == "ended" and state["ended_at"] == summary["ended_at"]
    assert ts(state["ended_at"]) >= ts(state["started_at"])


# ---------------------------------------------------------------------------
# API-47b: INT-3 at the live week boundary (Sunday 23:30 vs Monday 00:00 in Chicago, CST after DST)
# ---------------------------------------------------------------------------
def _oracle_meeting_status(now: str, scorecard_week: str, meeting_week: str) -> dict[str, str]:
    o = oracle.Oracle(SEED, oracle.parse_ts(now))
    w, cw = date.fromisoformat(scorecard_week), date.fromisoformat(meeting_week)
    return {m["id"]: o.measurable_status(m, w, cw) for m in SEED["measurables"] if m["team_id"] == LEAD}


@pytest.mark.parametrize(
    ("now", "scorecard_week", "meeting_week"),
    [
        pytest.param("2026-11-16T05:30:00Z", "2026-11-02", "2026-11-09", id="sun_23_30_local"),
        pytest.param("2026-11-16T06:00:00Z", "2026-11-09", "2026-11-16", id="mon_00_00_local"),
    ],
)
def test_API_47b_scorecard_week_follows_the_local_week_at_start(
    as_user: AsUser, now: str, scorecard_week: str, meeting_week: str
) -> None:
    reset_stack(now)
    casey = as_user(TM_LEAD)  # log in after the reset
    started = start_meeting(casey)
    assert started["scorecard_week"] == scorecard_week, f"started at {now}"
    summary = end(casey, started["id"])
    assert summary["scorecard_week"] == scorecard_week
    expected = _oracle_meeting_status(now, scorecard_week, meeting_week)
    assert summary["measurable_status"] == expected
    assert summary["measurables"] == [
        {"id": m, "name": MEASURABLES[m]["name"], "status": expected[m]} for m in sorted(expected)
    ]
    assert get_ok(casey, mt_path(LEAD, started["id"], "/summary")) == summary


def test_API_47b_plan_values_at_the_boundary(as_user: AsUser) -> None:
    """Hand-checked against seed.json, independent of the oracle: for week Nov 9 at a meeting in week
    Nov 16, the unscored m1..m4 cells are closed (off_track), and m5 = 520 meets >= 500."""
    reset_stack("2026-11-16T06:00:00Z")
    casey = as_user(TM_LEAD)
    summary = end(casey, start_meeting(casey)["id"])
    assert summary["scorecard_week"] == "2026-11-09"
    assert summary["measurable_status"] == {
        "m1": "off_track",
        "m2": "off_track",
        "m3": "off_track",
        "m4": "off_track",
        "m5": "on_track",
    }
