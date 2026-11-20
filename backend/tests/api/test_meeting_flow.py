"""Meeting page at API level: API-43..API-47.

API-43  full lifecycle; summary computed from what happened ...... MT-1..4, MT-8..10, INT-1, INT-3, RULE-7
API-44  MeetingState timer fields per section with the test clock . MT-1, MT-5, INT-4
API-45  join: idempotent, Observers allowed, ended -> 409 ......... MT-3, AUTH-3
API-46  seeded mt1 / mt2 MeetingState ............................ MT-9, INT-1, INT-3, RULE-7
API-47  summary lifecycle: active -> 409; next meeting allowed .... MT-2, MT-9, INT-1
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from datetime import date, timedelta

import httpx
import pytest

from .helpers import (
    ADMIN,
    AGENDA,
    ISSUE_KEYS,
    LEAD,
    MEASURABLES,
    MEETING_STATE_KEYS,
    OBS_LEAD,
    SEED,
    SUMMARY_KEYS,
    TM_LEAD,
    TM_LEAD_2,
    TM_LEAD_3,
    TM_SALES,
    TODO_KEYS,
    USERS,
    advance,
    advance_clock,
    assert_between,
    assert_error,
    assert_timer_consistent,
    end,
    expected_average,
    expected_issue,
    expected_todo,
    get_ok,
    join,
    meeting_state,
    mt_path,
    oracle,
    oracle_report,
    pick,
    rate,
    server_now,
    set_clock,
    start_meeting,
    to_conclude,
    ts,
    user_ref,
)

pytestmark = pytest.mark.api

AsUser = Callable[[str], httpx.Client]


def attendee(user_id: str) -> dict:
    return {"id": user_id, "name": USERS[user_id]["name"], "role": USERS[user_id]["role"]}


def oracle_measurable_status_after(extra_scores: list[dict], week: str, current_week: str) -> dict[str, str]:
    """Leadership statuses for `week`, computed by the independent oracle on the seed plus the scores
    entered during the test."""
    seed = copy.deepcopy(SEED)
    seed["scores"].extend(extra_scores)
    o = oracle.Oracle(seed, oracle.parse_ts("2026-11-11T15:00:00Z"))
    w, cw = date.fromisoformat(week), date.fromisoformat(current_week)
    return {m["id"]: o.measurable_status(m, w, cw) for m in seed["measurables"] if m["team_id"] == LEAD}


# ---------------------------------------------------------------------------
# API-43: the whole meeting, end to end, through REST
# ---------------------------------------------------------------------------
def test_API_43_full_meeting_lifecycle_and_summary(as_user: AsUser) -> None:
    casey, blake, ellis = as_user(TM_LEAD), as_user(TM_LEAD_2), as_user(OBS_LEAD)

    # --- start (MT-1, MT-2)
    t0 = server_now()
    s = start_meeting(casey)
    t1 = server_now()
    mt = s["id"]
    pick(s, MEETING_STATE_KEYS)
    assert s["agenda"] == AGENDA
    assert (s["team_id"], s["status"], s["section"], s["ended_at"]) == (LEAD, "active", "scorecard", None)
    assert s["facilitator"] == user_ref(TM_LEAD)
    assert s["attendees"] == [attendee(TM_LEAD)]
    assert (s["ratings"], s["average_rating"], s["issues_solved"], s["todos_created"]) == ([], None, [], [])
    assert s["scorecard_week"] == "2026-11-02", "last closed week at start (INT-3)"
    assert_between(s["started_at"], t0, t1)
    assert s["section_started_at"] == s["started_at"]
    assert_timer_consistent(s)

    # --- join (MT-3): idempotent, Observer allowed
    s = join(blake, mt)
    assert s["attendees"] == [attendee(TM_LEAD_2), attendee(TM_LEAD)]
    again = join(blake, mt)
    assert again["attendees"] == s["attendees"], "join is idempotent"
    s = join(ellis, mt)
    assert s["attendees"] == [attendee(TM_LEAD_2), attendee(TM_LEAD), attendee(OBS_LEAD)]
    assert s["facilitator"] == user_ref(TM_LEAD)

    # --- Scorecard section (MT-10): enter a missing score and Make it an Issue
    r = blake.put("/api/teams/team_lead/measurables/m5/scores/2026-11-02", json={"value": 510})
    assert r.status_code == 200 and r.json()["status"] == "on_track", r.text
    r = blake.post("/api/teams/team_lead/measurables/m3/scores/2026-11-02/issue")
    assert r.status_code == 201, r.text
    new_issue = r.json()
    assert new_issue["title"] == "Avg first response, week of Nov 2"

    s = advance(casey, mt, "scorecard")
    assert s["section"] == "ids" and s["section_limit_seconds"] == 3600
    assert ts(s["section_started_at"]) >= ts(s["started_at"])
    assert_timer_consistent(s)

    # --- IDS: add a To-Do on i2, then solve i2
    r = blake.post(
        "/api/teams/team_lead/issues/i2/todos",
        json={"title": "Exec call with account", "owner_id": TM_LEAD_2},
    )
    assert r.status_code == 201, r.text
    todo = r.json()
    r = blake.post("/api/teams/team_lead/issues/i2/solve", json={"note": "Exec sponsor assigned"})
    assert r.status_code == 200, r.text
    solved_i2 = r.json()
    # activity in another team during the meeting must not count (INT-1 is per team)
    assert (
        blake.post(
            "/api/teams/team_sales/issues/i8/todos", json={"title": "Sales follow-up", "owner_id": TM_SALES}
        ).status_code
        == 201
    )
    assert (
        blake.post("/api/teams/team_sales/issues/i8/solve", json={"note": "Sales solved"}).status_code == 200
    )

    s = meeting_state(ellis, mt)
    assert [pick(i, ISSUE_KEYS) for i in s["issues_solved"]] == [pick(solved_i2, ISSUE_KEYS)]
    assert [pick(t, TODO_KEYS) for t in s["todos_created"]] == [pick(todo, TODO_KEYS)]
    assert new_issue["id"] in [i["id"] for i in get_ok(casey, "/api/teams/team_lead/issues")]

    # --- Conclude: ratings (MT-8, RULE-7)
    s = advance(casey, mt, "ids")
    assert s["section"] == "conclude" and s["section_limit_seconds"] == 600
    assert rate(casey, mt, 8)["average_rating"] == 8.0
    s = rate(blake, mt, 9)
    assert s["average_rating"] == expected_average([8, 9]) == 8.5
    s = rate(blake, mt, 10)
    assert s["average_rating"] == expected_average([8, 10]) == 9.0
    assert s["ratings"] == [{"user_id": TM_LEAD_2, "rating": 10}, {"user_id": TM_LEAD, "rating": 8}]
    assert_error(casey.get(mt_path(LEAD, mt, "/summary")), 409, "conflict")

    # --- end (MT-4, MT-9)
    t2 = server_now()
    summary = end(casey, mt)
    t3 = server_now()
    statuses = oracle_measurable_status_after(
        [{"measurable_id": "m5", "week_start": "2026-11-02", "value": 510}], "2026-11-02", "2026-11-09"
    )
    assert statuses == {
        "m1": "off_track",
        "m2": "on_track",
        "m3": "off_track",
        "m4": "on_track",
        "m5": "on_track",
    }
    expected = {
        "meeting_id": mt,
        "team_id": LEAD,
        "started_at": s["started_at"],
        "ended_at": summary["ended_at"],
        "scorecard_week": "2026-11-02",
        "measurable_status": statuses,
        "issues_solved": ["i2"],
        "todos_created": [todo["id"]],
        "attendee_ids": [TM_LEAD_2, TM_LEAD, OBS_LEAD],
        "rating": 9.0,
        "measurables": [
            {"id": m, "name": MEASURABLES[m]["name"], "status": st} for m, st in statuses.items()
        ],
        "issues": [{"id": "i2", "title": "Two key accounts at risk"}],
        "todos": [{"id": todo["id"], "title": "Exec call with account", "owner": user_ref(TM_LEAD_2)}],
        "attendees": [user_ref(TM_LEAD_2), user_ref(TM_LEAD), user_ref(OBS_LEAD)],
    }
    got = pick(summary, SUMMARY_KEYS)
    for key in ("measurables", "issues", "todos", "attendees"):
        got[key] = sorted(got[key], key=lambda x: x["id"])
    assert got == expected
    assert_between(summary["ended_at"], t2, t3)

    # --- after the end
    state = meeting_state(blake, mt)
    assert state["status"] == "ended" and state["ended_at"] == summary["ended_at"]
    assert state["section"] == "conclude"
    assert get_ok(blake, mt_path(LEAD, mt, "/summary")) == summary
    assert get_ok(ellis, mt_path(LEAD, mt, "/summary")) == summary, "every attendee sees the summary"
    assert get_ok(casey, "/api/teams/team_lead/meetings/active") == {"meeting": None}
    assert_error(blake.post(mt_path(LEAD, mt, "/join")), 409, "conflict")
    assert_error(
        casey.post(mt_path(LEAD, mt, "/advance"), json={"from_section": "conclude"}), 409, "conflict"
    )
    assert_error(casey.post(mt_path(LEAD, mt, "/end")), 409, "conflict")
    assert_error(blake.put(mt_path(LEAD, mt, "/rating"), json={"rating": 3}), 409, "conflict")
    assert get_ok(blake, mt_path(LEAD, mt, "/summary")) == summary


# ---------------------------------------------------------------------------
# API-44: timer fields in every section move with the test clock; no auto-advance
# ---------------------------------------------------------------------------
def test_API_44_timer_fields_per_section(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    s = start_meeting(casey)
    mt = s["id"]

    advance_clock(100)
    s = meeting_state(casey, mt)
    assert (
        s["section"] == "scorecard" and 100 <= s["section_elapsed_seconds"] <= 115 and s["over_time"] is False
    )
    assert_timer_consistent(s)

    before_advance = server_now()
    s = advance(casey, mt, "scorecard")
    assert s["section"] == "ids"
    assert_between(s["section_started_at"], before_advance, server_now())
    assert ts(s["section_started_at"]) - ts(s["started_at"]) >= timedelta(seconds=100)
    assert s["section_elapsed_seconds"] <= 5 and s["over_time"] is False
    assert_timer_consistent(s)

    advance_clock(3500)
    s = meeting_state(casey, mt)
    assert s["section"] == "ids" and s["over_time"] is False and 3500 <= s["section_elapsed_seconds"] < 3600
    advance_clock(120)
    s = meeting_state(casey, mt)
    assert s["section"] == "ids" and s["over_time"] is True and s["section_elapsed_seconds"] >= 3620
    assert_timer_consistent(s)

    s = advance(casey, mt, "ids")
    assert s["section"] == "conclude" and s["over_time"] is False and s["section_elapsed_seconds"] <= 5
    advance_clock(601)
    s = meeting_state(casey, mt)
    assert s["section"] == "conclude" and s["over_time"] is True and s["section_elapsed_seconds"] >= 601
    assert_timer_consistent(s)
    assert s["status"] == "active", "an overrun Conclude does not end the meeting"


def test_API_44_server_now_tracks_the_test_clock(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    pinned = ts(set_clock("2026-11-11T17:00:00Z"))
    s = meeting_state(casey, mt)
    assert pinned <= ts(s["server_now"]) <= pinned + timedelta(seconds=15)
    assert s["section_elapsed_seconds"] >= (pinned - ts(s["section_started_at"])).total_seconds() - 1
    assert s["over_time"] is True
    assert_timer_consistent(s)


# ---------------------------------------------------------------------------
# API-45: join semantics
# ---------------------------------------------------------------------------
def test_API_45_join_is_idempotent_and_open_to_observers(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    for _ in range(3):
        s = join(as_user(OBS_LEAD), mt)
    assert s["attendees"] == [attendee(TM_LEAD), attendee(OBS_LEAD)]
    s = join(casey, mt)  # the facilitator joining again changes nothing
    assert s["attendees"] == [attendee(TM_LEAD), attendee(OBS_LEAD)]
    s = join(as_user(ADMIN), mt)
    assert [a["id"] for a in s["attendees"]] == [ADMIN, TM_LEAD, OBS_LEAD]
    assert s["facilitator"] == user_ref(TM_LEAD)


def test_API_45_join_from_another_team_is_404(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    assert_error(as_user(TM_SALES).post(mt_path(LEAD, mt, "/join")), 404, "not_found")
    assert_error(as_user("u7").post(mt_path("team_sales", mt, "/join")), 404, "not_found")
    assert [a["id"] for a in meeting_state(casey, mt)["attendees"]] == [TM_LEAD]


@pytest.mark.parametrize("meeting_id", ["mt1", "mt2"])
def test_API_45_joining_an_ended_meeting_is_409(as_user: AsUser, meeting_id: str) -> None:
    dana = as_user(TM_LEAD_3)
    before = get_ok(dana, mt_path(LEAD, meeting_id))
    assert_error(dana.post(mt_path(LEAD, meeting_id, "/join")), 409, "conflict")
    assert get_ok(dana, mt_path(LEAD, meeting_id))["attendees"] == before["attendees"]


# ---------------------------------------------------------------------------
# API-46: the seeded ended meetings as MeetingState
# ---------------------------------------------------------------------------
SEEDED_STATE = {
    "mt1": {
        "facilitator": "u3",
        "started_at": "2026-10-28T15:00:00Z",
        "ended_at": "2026-10-28T16:15:00Z",
        "ratings": [("u1", 8), ("u2", 9), ("u3", 7)],
        "scorecard_week": "2026-10-19",
        "issues_solved": ["i7"],
        "todos_created": ["t20"],
    },
    "mt2": {
        "facilitator": "u2",
        "started_at": "2026-11-04T15:00:00Z",
        "ended_at": "2026-11-04T16:20:00Z",
        "ratings": [("u1", 8), ("u2", 9), ("u3", 8), ("u4", 8)],
        "scorecard_week": "2026-10-26",
        "issues_solved": ["i6"],
        "todos_created": ["t30"],
    },
}


@pytest.mark.parametrize("meeting_id", ["mt1", "mt2"])
def test_API_46_seeded_meeting_state(as_user: AsUser, meeting_id: str) -> None:
    exp = SEEDED_STATE[meeting_id]
    block = oracle_report()["teams"][LEAD]["meetings"][meeting_id]
    s = get_ok(as_user(OBS_LEAD), mt_path(LEAD, meeting_id))
    pick(s, MEETING_STATE_KEYS)
    assert (s["id"], s["team_id"], s["status"]) == (meeting_id, LEAD, "ended")
    assert s["facilitator"] == user_ref(exp["facilitator"])
    assert (s["started_at"], s["ended_at"]) == (exp["started_at"], exp["ended_at"])
    assert s["agenda"] == AGENDA
    assert s["attendees"] == [attendee(u) for u in ["u1", "u2", "u3", "u4", "u5"]]
    assert s["ratings"] == [{"user_id": u, "rating": v} for u, v in exp["ratings"]]
    assert s["average_rating"] == block["rating"] == expected_average([v for _, v in exp["ratings"]])
    assert s["scorecard_week"] == exp["scorecard_week"] == block["scorecard_week"]
    assert [pick(i, ISSUE_KEYS) for i in s["issues_solved"]] == [
        expected_issue(i) for i in exp["issues_solved"]
    ]
    assert [pick(t, TODO_KEYS) for t in s["todos_created"]] == [
        expected_todo(t) for t in exp["todos_created"]
    ]
    assert s["section"] in {"scorecard", "ids", "conclude"}


# ---------------------------------------------------------------------------
# API-47: summary availability and the next meeting
# ---------------------------------------------------------------------------
def test_API_47_summary_of_active_meeting_is_409_and_next_meeting_is_allowed(as_user: AsUser) -> None:
    casey, dana = as_user(TM_LEAD), as_user(TM_LEAD_3)
    first = start_meeting(casey)["id"]
    assert_error(casey.get(mt_path(LEAD, first, "/summary")), 409, "conflict")
    advance(casey, first, "scorecard")
    assert_error(dana.get(mt_path(LEAD, first, "/summary")), 409, "conflict")
    r = casey.post("/api/teams/team_lead/issues/i3/solve", json={"note": "Solved in the first meeting"})
    assert r.status_code == 200, r.text
    first_summary = end(casey, first)
    assert first_summary["issues_solved"] == ["i3"]
    assert first_summary["rating"] is None, "no ratings means no score"
    assert first_summary["attendee_ids"] == [TM_LEAD]

    advance_clock(60)
    second = start_meeting(dana)
    assert second["id"] not in {first, "mt1", "mt2"}
    assert second["facilitator"] == user_ref(TM_LEAD_3)
    assert second["issues_solved"] == [] and second["todos_created"] == [], (
        "earlier work is not in this meeting"
    )
    assert second["scorecard_week"] == "2026-11-02"
    assert get_ok(casey, "/api/teams/team_lead/meetings/active")["meeting"]["id"] == second["id"]
    assert get_ok(casey, mt_path(LEAD, first, "/summary")) == first_summary
    to_conclude(dana, second["id"])
    assert end(dana, second["id"])["issues_solved"] == []


def test_API_47_unknown_meeting_is_404(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    assert_error(casey.get(mt_path(LEAD, "mt_nope")), 404, "not_found")
    assert_error(casey.get(mt_path(LEAD, "mt_nope", "/summary")), 404, "not_found")
    assert get_ok(casey, mt_path(LEAD, "mt1", "/summary"))["meeting_id"] == "mt1"  # positive control
