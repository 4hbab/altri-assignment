"""Team page and identity at API level: API-26..API-42.

API-26  session lifecycle and public endpoints ................ AUTH-1, PLAT-3
API-27  /api/me ................................................ AUTH-2
API-28  team detail, members and owner_candidates .............. AUTH-2, IS-6, INT-6
API-29  scorecard payload (13 weeks, every cell == oracle) ...... SC-1, RULE-1
API-30  score set / clear with null / decimal round-trip ........ SC-2, RULE-1
API-31  unsolved Issue payloads in Issue order ................. IS-1, RULE-6
API-32  solved Issues list ...................................... IS-2
API-33  create Issue, owner is the caller ....................... IS-3, RULE-6
API-34  set and clear priority reorders ......................... IS-4, RULE-6
API-35  solve, then solve again -> 409 .......................... IS-5
API-36  To-Do on a solved Issue ................................. IS-6
API-37  To-Do payloads, overdue flags, source Issue ............. TD-1, RULE-3
API-38  last closed week's completion ........................... TD-2, RULE-2
API-39  done / undo with done_at from the server clock .......... TD-3, RULE-2, INT-4
API-40  rocks payload ........................................... RK-1, RULE-4, RULE-5, INT-12
API-41  team page values == oracle at other pinned instants ..... SC-1, TD-1, TD-2, RK-1, IS-1, INT-4 (DST)
API-42  created_at follows the advancing clock .................. INT-2, INT-4, RULE-6
"""

from __future__ import annotations

import re
import secrets
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from .helpers import (
    ADMIN,
    CURRENT_WEEK,
    ISSUE_KEYS,
    LAST_CLOSED_WEEK,
    LEAD,
    MEASURABLES,
    OBS_LEAD,
    OPS,
    ROCKS,
    SALES,
    SCORE_PATH,
    SEED,
    SEED_NOW,
    TM_LEAD,
    TM_LEAD_2,
    TM_LEAD_3,
    TM_SALES,
    TODO_KEYS,
    USERS,
    WEB_ORIGIN,
    WINDOW,
    AsUser,
    advance_clock,
    assert_between,
    assert_error,
    expected_issue,
    expected_todo,
    get_ok,
    http_client,
    is_number,
    login,
    oracle_report,
    pick,
    raw_request,
    reset_stack,
    score_cell,
    seed_score,
    seed_todo_order,
    server_now,
    server_ts,
    set_clock,
    start_meeting,
    stored_score,
    ts,
    user_ref,
    ws_expect_close,
)

pytestmark = pytest.mark.api


# ---------------------------------------------------------------------------
# API-26: session lifecycle and the public surface
# ---------------------------------------------------------------------------
def test_API_26_public_user_switcher_list(anon: httpx.Client) -> None:
    r = anon.get("/api/users")
    assert r.status_code == 200, r.text
    expected = [
        {"id": u["id"], "name": u["name"], "role": u["role"]}
        for u in sorted(SEED["users"], key=lambda u: u["id"])
    ]
    assert r.json() == expected, "sorted by id, and no emails or other fields leak from a public endpoint"


def test_API_26_sign_in_sets_httponly_lax_cookie(anon: httpx.Client) -> None:
    r = anon.post("/api/session", json={"user_id": TM_LEAD_2})
    assert r.status_code == 200, r.text
    assert pick(r.json(), ("id", "name", "role")) == {
        "id": "u2",
        "name": "Blake Brooks",
        "role": "team_member",
    }
    set_cookie = [v for k, v in r.headers.multi_items() if k.lower() == "set-cookie"]
    session_cookie = [c for c in set_cookie if c.startswith("l10_session=")]
    assert len(session_cookie) == 1, set_cookie
    attrs = [a.strip().lower() for a in session_cookie[0].split(";")]
    assert "httponly" in attrs, session_cookie
    assert "samesite=lax" in attrs, session_cookie
    me = get_ok(anon, "/api/me")
    assert me["id"] == "u2"


@pytest.mark.parametrize("body", [{"user_id": "u_nope"}, {"user_id": ""}, {}, {"user_id": 1}])
def test_API_26_sign_in_as_unknown_user_is_422(anon: httpx.Client, body: dict) -> None:
    r = anon.post("/api/session", json=body)
    assert_error(r, 422, "validation_error")
    assert "l10_session" not in anon.cookies
    assert_error(anon.get("/api/me"), 401, "unauthenticated")


def test_API_26_sign_out_clears_the_session(as_user: AsUser) -> None:
    client = as_user(TM_LEAD)
    assert get_ok(client, "/api/me")["id"] == TM_LEAD
    r = client.delete("/api/session")
    assert r.status_code == 204, r.text
    assert_error(client.get("/api/me"), 401, "unauthenticated")
    assert_error(client.get("/api/teams/team_lead/scorecard"), 401, "unauthenticated")


def test_API_26b_replaying_a_signed_out_session_cookie_is_401_and_4401(as_user: AsUser) -> None:
    """Sessions are server-side (contracts.md section 3, `sessions`): sign-out revokes the id itself, so a
    copy of the cookie taken before sign-out is useless afterwards, over REST and over the WebSocket."""
    casey = as_user(TM_LEAD)
    old = casey.cookies.get("l10_session")
    assert old
    replay_headers = {"Cookie": f"l10_session={old}"}

    with http_client() as replay:  # positive control: before sign-out the copied value works anywhere
        r = replay.get("/api/me", headers=replay_headers)
        assert r.status_code == 200 and r.json()["id"] == TM_LEAD, r.text

    assert casey.delete("/api/session").status_code == 204

    with http_client() as replay:
        assert_error(replay.get("/api/me", headers=replay_headers), 401, "unauthenticated")
        assert_error(
            replay.get("/api/teams/team_lead/scorecard", headers=replay_headers), 401, "unauthenticated"
        )
        assert_error(
            replay.post("/api/teams/team_lead/issues", headers=replay_headers, json={"title": "Replay"}),
            401,
            "unauthenticated",
        )
    assert ws_expect_close(LEAD, {**replay_headers, "Origin": WEB_ORIGIN}) == 4401
    assert "Replay" not in [i["title"] for i in get_ok(as_user(TM_LEAD_2), "/api/teams/team_lead/issues")]


def test_API_26b_signing_in_again_revokes_the_previous_cookie(anon: httpx.Client) -> None:
    login(anon, TM_LEAD)
    first = anon.cookies.get("l10_session")
    login(anon, TM_LEAD_2)  # the same browser signs in as someone else
    second = anon.cookies.get("l10_session")
    assert first and second and first != second
    with http_client() as replay:
        assert_error(
            replay.get("/api/me", headers={"Cookie": f"l10_session={first}"}), 401, "unauthenticated"
        )
        r = replay.get("/api/me", headers={"Cookie": f"l10_session={second}"})
        assert r.status_code == 200 and r.json()["id"] == TM_LEAD_2, r.text
    assert get_ok(anon, "/api/me")["id"] == TM_LEAD_2


def test_API_26c_unknown_or_tampered_session_id_is_401(as_user: AsUser) -> None:
    """A session id is looked up server-side: random ids of the right size, and a real id with one
    character changed, are not sessions."""
    casey = as_user(TM_LEAD)
    real = casey.cookies.get("l10_session")
    assert real
    flipped = real[:-1] + ("A" if real[-1] != "A" else "B")
    candidates = [
        secrets.token_urlsafe(32),
        secrets.token_hex(16),
        secrets.token_hex(32),
        flipped,
        real + "x",
    ]
    for value in candidates:
        headers = {"Cookie": f"l10_session={value}"}
        with http_client() as forged:
            assert_error(forged.get("/api/me", headers=headers), 401, "unauthenticated")
            assert_error(forged.get("/api/teams/team_lead/issues", headers=headers), 401, "unauthenticated")
        assert ws_expect_close(LEAD, {**headers, "Origin": WEB_ORIGIN}) == 4401, value
    assert get_ok(casey, "/api/me")["id"] == TM_LEAD, "positive control: the real session still works"


def test_API_26d_clock_and_server_now_have_millisecond_precision(as_user: AsUser) -> None:
    """contracts.md section 1: GET /api/clock and every `server_now` carry milliseconds (`...:00.123Z`);
    every other timestamp has second precision."""
    casey = as_user(TM_LEAD)
    clock = server_ts(get_ok(casey, "/api/clock")["now"])
    state = start_meeting(casey)
    now = server_ts(state["server_now"])
    assert clock <= now + timedelta(seconds=1)
    assert ts(state["started_at"]) <= now  # other timestamps keep second precision
    assert ts(state["section_started_at"]) == ts(state["started_at"])
    active = get_ok(casey, "/api/teams/team_lead/meetings/active")["meeting"]
    assert server_ts(active["server_now"]) >= now


def test_API_26_health_and_clock_are_public(anon: httpx.Client) -> None:
    r = anon.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    now = server_ts(anon.get("/api/clock").json()["now"])
    pinned = ts(SEED_NOW)
    assert pinned <= now <= pinned + timedelta(seconds=60), "reset pins the clock to the seed's now (INT-4)"


def test_API_26_clock_reflects_test_clock_changes(anon: httpx.Client) -> None:
    assert set_clock("2026-11-12T03:00:00Z") == "2026-11-12T03:00:00Z"
    now = server_ts(anon.get("/api/clock").json()["now"])
    assert ts("2026-11-12T03:00:00Z") <= now <= ts("2026-11-12T03:00:30Z")
    advanced = ts(advance_clock(90))
    assert advanced >= ts("2026-11-12T03:01:30Z")
    assert server_ts(anon.get("/api/clock").json()["now"]) >= advanced


# ---------------------------------------------------------------------------
# API-27: /api/me
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("user_id", "team_ids"),
    [
        pytest.param(ADMIN, [LEAD, OPS, SALES], id="admin_all_teams"),
        pytest.param(TM_LEAD_2, [LEAD, SALES], id="u2"),
        pytest.param(OBS_LEAD, [LEAD], id="u5_observer"),
        pytest.param("u9", [OPS], id="u9"),
    ],
)
def test_API_27_me(as_user: AsUser, user_id: str, team_ids: list[str]) -> None:
    me = get_ok(as_user(user_id), "/api/me")
    u = USERS[user_id]
    assert pick(me, ("id", "name", "role")) == {"id": user_id, "name": u["name"], "role": u["role"]}
    teams = {t["id"]: t["name"] for t in SEED["teams"]}
    assert me["teams"] == [{"id": t, "name": teams[t]} for t in sorted(team_ids, key=lambda t: teams[t])], (
        "teams sorted by name"
    )
    assert "email" not in me or me["email"] == u["email"]


# ---------------------------------------------------------------------------
# API-28: team detail, members and owner candidates (INT-6)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reader", "team_id", "name", "member_ids", "candidate_names"),
    [
        pytest.param(
            TM_LEAD,
            LEAD,
            "Leadership",
            ["u1", "u2", "u3", "u4", "u5"],
            ["Avery Admin", "Blake Brooks", "Casey Cho", "Dana Diaz"],
            id="leadership",
        ),
        pytest.param(
            TM_SALES,
            SALES,
            "Sales",
            ["u2", "u6", "u7"],
            ["Avery Admin", "Blake Brooks", "Finley Ford"],
            id="sales",
        ),
        pytest.param(
            ADMIN,
            OPS,
            "Operations",
            ["u4", "u8", "u9"],
            ["Avery Admin", "Dana Diaz", "Harper Hill", "Indy Ito"],
            id="operations_as_admin",
        ),
    ],
)
def test_API_28_team_detail_and_owner_candidates(
    as_user: AsUser, reader: str, team_id: str, name: str, member_ids: list[str], candidate_names: list[str]
) -> None:
    detail = get_ok(as_user(reader), f"/api/teams/{team_id}")
    assert detail["id"] == team_id and detail["name"] == name
    assert detail["members"] == [
        {"id": u, "name": USERS[u]["name"], "role": USERS[u]["role"]} for u in sorted(member_ids)
    ], "members sorted by id"
    by_name = {u["name"]: u["id"] for u in SEED["users"]}
    assert detail["owner_candidates"] == [{"id": by_name[n], "name": n} for n in candidate_names], (
        "Admins and Team Members of the team, plus any Admin; never Observers; sorted by name"
    )


# ---------------------------------------------------------------------------
# API-29: scorecard payload
# ---------------------------------------------------------------------------
def _check_goal(actual: dict, seed_goal: dict) -> None:
    assert actual["type"] == seed_goal["type"]
    for key in ("value", "min", "max"):
        if key in seed_goal:
            assert is_number(actual.get(key)) and actual[key] == seed_goal[key], (key, actual)
        else:
            assert actual.get(key) is None, (key, actual)


def _check_scorecard(sc: dict, team_id: str, now: str = SEED_NOW) -> int:
    expected_status = oracle_report(now)["teams"][team_id]["measurable_status"]
    weeks = list(next(iter(expected_status.values()))) if expected_status else None
    if weeks is not None:
        assert sc["weeks"] == weeks
    assert len(sc["weeks"]) == 13
    assert sc["current_week"] == sc["weeks"][-1]
    assert sc["last_closed_week"] == sc["weeks"][-2]
    team_measurables = sorted(
        (m for m in SEED["measurables"] if m["team_id"] == team_id), key=lambda m: m["id"]
    )
    assert [m["id"] for m in sc["measurables"]] == [m["id"] for m in team_measurables]
    checked = 0
    for row, seed_m in zip(sc["measurables"], team_measurables, strict=True):
        assert row["name"] == seed_m["name"] and row["unit"] == seed_m["unit"]
        assert row["owner"] == user_ref(seed_m["owner_id"])
        _check_goal(row["goal"], seed_m["goal"])
        assert [c["week_start"] for c in row["cells"]] == sc["weeks"]
        for cell in row["cells"]:
            w = cell["week_start"]
            assert cell["measurable_id"] == row["id"]
            expected_value = seed_score(row["id"], w)
            assert cell["value"] == expected_value, (row["id"], w, cell)
            assert cell["value"] is None or is_number(cell["value"]), cell
            assert cell["status"] == expected_status[row["id"]][w], (row["id"], w, cell)
            checked += 1
    return checked


def test_API_29_scorecard_window_and_headers(as_user: AsUser) -> None:
    sc = get_ok(as_user(TM_LEAD_2), "/api/teams/team_lead/scorecard")
    assert sc["weeks"] == WINDOW
    assert sc["weeks"][0] == "2026-08-17" and sc["weeks"][-1] == "2026-11-09"
    assert sc["current_week"] == CURRENT_WEEK and sc["last_closed_week"] == LAST_CLOSED_WEEK
    heads = {m["id"]: m for m in sc["measurables"]}
    assert heads["m1"]["name"] == "New deals closed" and heads["m1"]["unit"] == "count"
    assert heads["m1"]["owner"] == {"id": "u2", "name": "Blake Brooks"}
    assert heads["m1"]["goal"]["type"] == "at_least" and heads["m1"]["goal"]["value"] == 10
    assert heads["m3"]["goal"]["type"] == "between"
    assert (heads["m3"]["goal"]["min"], heads["m3"]["goal"]["max"]) == (2, 4)
    assert heads["m2"]["goal"]["value"] == 3.0 and heads["m2"]["unit"] == "%"


@pytest.mark.parametrize(
    ("measurable", "week", "value", "status"),
    [
        pytest.param("m1", "2026-11-02", 8, "off_track", id="m1_nov2_below_goal"),
        pytest.param("m2", "2026-11-02", 3.0, "on_track", id="m2_nov2_at_most_boundary"),
        pytest.param("m3", "2026-10-19", 2.0, "on_track", id="m3_oct19_between_lower_boundary"),
        pytest.param("m3", "2026-08-31", 4, "on_track", id="m3_aug31_between_upper_boundary"),
        pytest.param("m5", "2026-08-31", 500, "on_track", id="m5_aug31_at_least_boundary"),
        pytest.param("m5", "2026-10-19", None, "off_track", id="m5_oct19_closed_no_score"),
        pytest.param("m5", "2026-11-02", None, "off_track", id="m5_nov2_closed_no_score"),
        pytest.param("m5", "2026-11-09", 520, "on_track", id="m5_nov9_current_week_scored"),
        pytest.param("m1", "2026-11-09", None, "pending", id="m1_nov9_current_week_empty"),
        pytest.param("m4", "2026-10-26", 0, "off_track", id="m4_oct26_exactly_miss"),
    ],
)
def test_API_29_scorecard_cells_match_e2e05(
    as_user: AsUser, measurable: str, week: str, value: float | None, status: str
) -> None:
    sc = get_ok(as_user(TM_LEAD_2), "/api/teams/team_lead/scorecard")
    row = [m for m in sc["measurables"] if m["id"] == measurable][0]
    cell = [c for c in row["cells"] if c["week_start"] == week][0]
    assert cell == {"measurable_id": measurable, "week_start": week, "value": value, "status": status}


@pytest.mark.parametrize(("team_id", "cells"), [(LEAD, 65), (SALES, 13), (OPS, 13)])
def test_API_29_every_cell_equals_the_oracle(as_user: AsUser, team_id: str, cells: int) -> None:
    sc = get_ok(as_user(ADMIN), f"/api/teams/{team_id}/scorecard")
    assert _check_scorecard(sc, team_id) == cells


def test_API_29_observer_sees_the_same_scorecard(as_user: AsUser) -> None:
    observer_view = get_ok(as_user(OBS_LEAD), "/api/teams/team_lead/scorecard")
    assert observer_view == get_ok(as_user(TM_LEAD), "/api/teams/team_lead/scorecard")
    assert _check_scorecard(observer_view, LEAD) == 65


# ---------------------------------------------------------------------------
# API-30: set, clear (null) and round-trip scores
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("measurable", "week", "value", "status"),
    [
        pytest.param("m5", "2026-11-09", None, "pending", id="clear_current_week_to_pending"),
        pytest.param("m1", "2026-11-02", None, "off_track", id="clear_closed_week_to_off_track"),
        pytest.param("m1", "2026-11-09", None, "pending", id="clear_unscored_cell_is_idempotent"),
        pytest.param("m1", "2026-11-02", 10, "on_track", id="at_least_boundary"),
        pytest.param("m2", "2026-11-09", 3.0, "on_track", id="at_most_boundary_decimal"),
        pytest.param("m2", "2026-11-09", 3.01, "off_track", id="at_most_just_over"),
        pytest.param("m3", "2026-11-09", 4.5, "off_track", id="between_above_max"),
        pytest.param("m3", "2026-11-09", 4, "on_track", id="between_max_boundary"),
        pytest.param("m3", "2026-11-09", 1.99, "off_track", id="between_below_min"),
        pytest.param("m4", "2026-11-09", 1, "on_track", id="exactly"),
        pytest.param("m4", "2026-11-09", 1.5, "off_track", id="exactly_miss"),
        pytest.param("m5", "2026-10-19", 499.99, "off_track", id="fill_missing_closed_week_below"),
        pytest.param("m5", "2026-10-19", 500, "on_track", id="fill_missing_closed_week_boundary"),
        pytest.param("m1", "2026-11-09", 0, "off_track", id="zero_is_a_score_not_empty"),
    ],
)
def test_API_30_set_and_clear_scores(
    as_user: AsUser, measurable: str, week: str, value: float | None, status: str
) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put(f"/api/teams/team_lead/measurables/{measurable}/scores/{week}", json={"value": value})
    assert r.status_code == 200, r.text
    expected = {"measurable_id": measurable, "week_start": week, "value": value, "status": status}
    assert r.json() == expected
    assert score_cell(blake, measurable, week) == expected
    assert score_cell(as_user(TM_LEAD), measurable, week) == expected


def _raw_value(text: str) -> str:
    """The `value` number exactly as written in a Cell response body."""
    match = re.search(r'"value"\s*:\s*(-?[0-9][0-9.eE+-]*)', text)
    assert match, text
    return match.group(1)


@pytest.mark.parametrize(
    ("written", "stored", "echoed"),
    [
        pytest.param("999999999999.0003", "999999999999.0003", "999999999999.0003", id="max_magnitude_4dp"),
        pytest.param("-999999999999.9999", "-999999999999.9999", "-999999999999.9999", id="negative_max"),
        pytest.param("0.0001", "0.0001", "0.0001", id="smallest_step"),
        pytest.param("3.0", "3.0000", "3.0", id="whole_number_keeps_point"),
        pytest.param("4.5", "4.5000", "4.5", id="one_decimal"),
        pytest.param("12", "12.0000", "12.0", id="integer"),
    ],
)
def test_API_30_score_decimal_round_trips_exactly(
    as_user: AsUser, written: str, stored: str, echoed: str
) -> None:
    """Scores keep their exact decimal value end to end: parsed from the JSON text as a decimal (never a
    float), stored exactly, and written back as the exact JSON number (contracts.md section 1)."""
    blake = as_user(TM_LEAD_2)
    r = raw_request(blake, "PUT", SCORE_PATH, f'{{"value": {written}}}')
    assert r.status_code == 200, r.text
    assert _raw_value(r.text) == echoed, r.text
    assert stored_score("m1", "2026-11-09") == stored
    sc = blake.get("/api/teams/team_lead/scorecard")
    assert sc.status_code == 200
    compact = sc.text.replace(" ", "")
    assert f'"measurable_id":"m1","week_start":"2026-11-09","value":{echoed},' in compact, sc.text


def test_API_30_cleared_score_makes_make_it_an_issue_unavailable_for_pending(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put("/api/teams/team_lead/measurables/m5/scores/2026-11-09", json={"value": 400})
    assert r.json()["status"] == "off_track"
    created = blake.post("/api/teams/team_lead/measurables/m5/scores/2026-11-09/issue")
    assert created.status_code == 201, created.text
    assert created.json()["title"] == "Cash on hand, week of Nov 9"
    cleared = blake.put("/api/teams/team_lead/measurables/m3/scores/2026-11-09", json={"value": None})
    assert cleared.json()["status"] == "pending"
    assert_error(
        blake.post("/api/teams/team_lead/measurables/m3/scores/2026-11-09/issue"), 422, "validation_error"
    )


# ---------------------------------------------------------------------------
# API-31 / API-32: Issue payloads
# ---------------------------------------------------------------------------
def test_API_31_unsolved_issues_full_payload_in_issue_order(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    issues = get_ok(blake, "/api/teams/team_lead/issues")
    assert [i["id"] for i in issues] == ["i2", "i1", "i5", "i3", "i4"]
    assert [i["id"] for i in issues] == oracle_report()["teams"][LEAD]["issue_order"]
    assert [pick(i, ISSUE_KEYS) for i in issues] == [
        expected_issue(i) for i in ("i2", "i1", "i5", "i3", "i4")
    ]
    i5 = issues[2]
    assert i5["source"] == {
        "measurable_id": "m1",
        "measurable_name": "New deals closed",
        "week_start": "2026-11-02",
    }
    assert issues[1]["source"] is None
    assert get_ok(blake, "/api/teams/team_lead/issues?status=unsolved") == issues


@pytest.mark.parametrize(("team_id", "ids"), [(SALES, ["i8"]), (OPS, ["i9"])])
def test_API_31_other_teams_unsolved_issues(as_user: AsUser, team_id: str, ids: list[str]) -> None:
    issues = get_ok(as_user(ADMIN), f"/api/teams/{team_id}/issues")
    assert [pick(i, ISSUE_KEYS) for i in issues] == [expected_issue(i) for i in ids]


def test_API_31_unknown_status_filter_is_422(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    assert_error(casey.get("/api/teams/team_lead/issues?status=everything"), 422, "validation_error")
    assert [i["id"] for i in get_ok(casey, "/api/teams/team_lead/issues?status=solved")] == ["i6", "i7"]


def test_API_32_solved_issues_most_recent_first_with_note(as_user: AsUser) -> None:
    solved = get_ok(as_user(TM_LEAD_2), "/api/teams/team_lead/issues?status=solved")
    assert [i["id"] for i in solved] == ["i6", "i7"]
    assert [pick(i, ISSUE_KEYS) for i in solved] == [expected_issue("i6"), expected_issue("i7")]
    assert solved[0]["solved_at"] == "2026-11-04T15:40:00Z"
    assert solved[0]["resolution_note"] == "Bank holiday moved the run; added a reminder."
    assert solved[0]["source"] == {
        "measurable_id": "m4",
        "measurable_name": "Payroll runs",
        "week_start": "2026-10-26",
    }
    assert solved[1]["solved_at"] == "2026-10-28T15:30:00Z" and solved[1]["source"] is None
    assert get_ok(as_user(ADMIN), "/api/teams/team_sales/issues?status=solved") == []


def test_API_32b_solved_at_the_same_second_sorts_by_id_ascending(as_user: AsUser) -> None:
    """contracts.md section 4: solved list is most recently solved first, ties by id ascending. i1 and i3
    are solved within the same pinned second; i3's write lands ~0.3 s later, so an order taken from
    sub-second storage (or from insertion order) puts i3 first and fails."""
    casey = as_user(TM_LEAD)
    pinned = "2026-11-11T16:00:00Z"
    set_clock(pinned)
    r1 = casey.post("/api/teams/team_lead/issues/i1/solve", json={"note": "First"})
    assert r1.status_code == 200, r1.text
    set_clock(pinned)
    time.sleep(0.3)
    r3 = casey.post("/api/teams/team_lead/issues/i3/solve", json={"note": "Second"})
    assert r3.status_code == 200, r3.text
    assert r1.json()["solved_at"] == r3.json()["solved_at"] == pinned, "precondition: the same second"

    solved = get_ok(casey, "/api/teams/team_lead/issues?status=solved")
    assert [i["id"] for i in solved] == ["i1", "i3", "i6", "i7"]
    assert [i["solved_at"] for i in solved[:2]] == [pinned, pinned]


# ---------------------------------------------------------------------------
# API-33: create Issue
# ---------------------------------------------------------------------------
def test_API_33_create_issue_owned_by_caller_listed_by_rule(as_user: AsUser) -> None:
    dana = as_user(TM_LEAD_3)
    t0 = server_now()
    r = dana.post("/api/teams/team_lead/issues", json={"title": "  Warehouse Wi-Fi drops  "})
    t1 = server_now()
    assert r.status_code == 201, r.text
    wifi = r.json()
    assert pick(wifi, ISSUE_KEYS) | {"id": "?", "created_at": "?"} == {
        "id": "?",
        "team_id": LEAD,
        "title": "Warehouse Wi-Fi drops",
        "owner": user_ref(TM_LEAD_3),
        "priority": None,
        "created_at": "?",
        "solved_at": None,
        "resolution_note": None,
        "source": None,
    }
    assert_between(wifi["created_at"], t0, t1)
    assert wifi["id"] not in {i["id"] for i in SEED["issues"]}

    r = dana.post("/api/teams/team_lead/issues", json={"title": "Printer jams", "priority": 3})
    assert r.status_code == 201, r.text
    printer = r.json()
    assert printer["priority"] == 3 and printer["owner"] == user_ref(TM_LEAD_3)

    order = [i["id"] for i in get_ok(as_user(TM_LEAD), "/api/teams/team_lead/issues")]
    assert order == ["i2", "i1", "i5", "i3", printer["id"], "i4", wifi["id"]]


def test_API_33_explicit_null_priority_is_allowed(as_user: AsUser) -> None:
    r = as_user(TM_LEAD).post("/api/teams/team_lead/issues", json={"title": "No priority", "priority": None})
    assert r.status_code == 201, r.text
    assert r.json()["priority"] is None


# ---------------------------------------------------------------------------
# API-34: set and clear priority
# ---------------------------------------------------------------------------
def test_API_34_priority_changes_reorder_the_list(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)

    def order() -> list[str]:
        return [i["id"] for i in get_ok(blake, "/api/teams/team_lead/issues")]

    r = blake.patch("/api/teams/team_lead/issues/i4", json={"priority": 5})
    assert r.status_code == 200, r.text
    assert pick(r.json(), ISSUE_KEYS) == expected_issue("i4") | {"priority": 5}
    assert order() == ["i4", "i2", "i1", "i5", "i3"], "within priority 5, i4 (Sep 1) is the oldest"

    r = blake.patch("/api/teams/team_lead/issues/i4", json={"priority": None})
    assert r.status_code == 200 and r.json()["priority"] is None
    assert order() == ["i2", "i1", "i5", "i3", "i4"]

    blake.patch("/api/teams/team_lead/issues/i3", json={"priority": None})
    assert order() == ["i2", "i1", "i5", "i4", "i3"], "no priority: oldest first (i4 Sep 1, i3 Oct 5)"

    r = blake.patch("/api/teams/team_lead/issues/i1", json={"priority": 1})
    assert r.json()["priority"] == 1
    assert order() == ["i2", "i5", "i1", "i4", "i3"]


# ---------------------------------------------------------------------------
# API-35: solve, and solving twice is a conflict
# ---------------------------------------------------------------------------
def test_API_35_solve_then_solve_again_is_409(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    t0 = server_now()
    r = casey.post("/api/teams/team_lead/issues/i1/solve", json={"note": "  Recruiter engaged  "})
    t1 = server_now()
    assert r.status_code == 200, r.text
    solved = r.json()
    assert solved["id"] == "i1" and solved["resolution_note"] == "Recruiter engaged"
    assert_between(solved["solved_at"], t0, t1)
    assert pick(solved, ISSUE_KEYS) | {"solved_at": None, "resolution_note": None} == expected_issue("i1")

    assert [i["id"] for i in get_ok(casey, "/api/teams/team_lead/issues")] == ["i2", "i5", "i3", "i4"]
    solved_list = get_ok(casey, "/api/teams/team_lead/issues?status=solved")
    assert [i["id"] for i in solved_list] == ["i1", "i6", "i7"]
    assert solved_list[0] == solved

    again = casey.post("/api/teams/team_lead/issues/i1/solve", json={"note": "Second note"})
    assert_error(again, 409, "conflict")
    assert get_ok(casey, "/api/teams/team_lead/issues?status=solved")[0] == solved, "note and time unchanged"


def test_API_35_solving_seeded_solved_issue_is_409(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    assert_error(casey.post("/api/teams/team_lead/issues/i6/solve", json={"note": "again"}), 409, "conflict")
    assert pick(get_ok(casey, "/api/teams/team_lead/issues?status=solved")[0], ISSUE_KEYS) == expected_issue(
        "i6"
    )


# ---------------------------------------------------------------------------
# API-36: a To-Do can be added to a solved Issue
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("issue_id", ["i7", "i6"])
def test_API_36_todo_on_seeded_solved_issue(as_user: AsUser, issue_id: str) -> None:
    r = as_user(TM_LEAD_2).post(
        f"/api/teams/team_lead/issues/{issue_id}/todos",
        json={"title": "Follow-up after solve", "owner_id": TM_LEAD_3},
    )
    assert r.status_code == 201, r.text
    todo = r.json()
    assert todo["source_issue"] == {"id": issue_id, "title": expected_issue(issue_id)["title"]}
    assert todo["due_date"] == "2026-11-18" and todo["owner"] == user_ref(TM_LEAD_3)


def test_API_36_todo_on_just_solved_issue(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    assert casey.post("/api/teams/team_lead/issues/i2/solve", json={"note": "Exec call"}).status_code == 200
    r = casey.post(
        "/api/teams/team_lead/issues/i2/todos",
        json={"title": "Exec call with account", "owner_id": TM_LEAD_2},
    )
    assert r.status_code == 201, r.text
    assert r.json()["source_issue"] == {"id": "i2", "title": "Two key accounts at risk"}
    assert r.json()["id"] in [t["id"] for t in get_ok(casey, "/api/teams/team_lead/todos")["todos"]]


# ---------------------------------------------------------------------------
# API-37: To-Do payloads and overdue flags
# ---------------------------------------------------------------------------
LEAD_TODO_ORDER = [
    "t1",
    "t2",
    "t10",
    "t11",
    "t12",
    "t21",
    "t20",
    "t22",
    "t23",
    "t24",
    "t25",
    "t28",
    "t26",
    "t27",
    "t29",
    "t31",
    "t30",
    "t32",
]


def test_API_37_leadership_todos_full_payload(as_user: AsUser) -> None:
    assert seed_todo_order(LEAD) == LEAD_TODO_ORDER
    body = get_ok(as_user(TM_LEAD_2), "/api/teams/team_lead/todos")
    todos = body["todos"]
    assert [t["id"] for t in todos] == LEAD_TODO_ORDER, "sorted by due_date, then created_at, then id"
    assert [pick(t, TODO_KEYS) for t in todos] == [expected_todo(t) for t in LEAD_TODO_ORDER]


def test_API_37_overdue_flags_and_sources(as_user: AsUser) -> None:
    todos = {t["id"]: t for t in get_ok(as_user(TM_LEAD_2), "/api/teams/team_lead/todos")["todos"]}
    assert sorted(i for i, t in todos.items() if t["overdue"]) == ["t12", "t31"]
    assert (
        sorted(i for i, t in todos.items() if t["overdue"]) == oracle_report()["teams"][LEAD]["overdue_todos"]
    )
    assert todos["t30"]["overdue"] is False, "due today is not overdue"
    assert todos["t32"]["overdue"] is False
    assert todos["t20"]["source_issue"] == {"id": "i7", "title": "Onboarding docs are outdated"}
    assert todos["t30"]["source_issue"] == {"id": "i6", "title": "Payroll runs, week of Oct 26"}
    assert [i for i, t in todos.items() if t["source_issue"] is not None] == ["t20", "t30"]
    assert todos["t11"]["done_at"] == "2026-11-02T05:30:00Z"


@pytest.mark.parametrize(("team_id", "ids"), [(SALES, ["t40"]), (OPS, ["t41"])])
def test_API_37_other_teams_todos(as_user: AsUser, team_id: str, ids: list[str]) -> None:
    todos = get_ok(as_user(ADMIN), f"/api/teams/{team_id}/todos")["todos"]
    assert [pick(t, TODO_KEYS) for t in todos] == [expected_todo(t) for t in ids]


# ---------------------------------------------------------------------------
# API-38: last closed week's completion
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("team_id", "completion"),
    [
        pytest.param(
            LEAD, {"due": 10, "done": 9, "rate_percent": 90, "meets_target": True}, id="leadership_9_of_10"
        ),
        pytest.param(SALES, None, id="sales_nothing_due"),
        pytest.param(OPS, {"due": 1, "done": 1, "rate_percent": 100, "meets_target": True}, id="operations"),
    ],
)
def test_API_38_last_closed_week_completion(as_user: AsUser, team_id: str, completion: dict | None) -> None:
    body = get_ok(as_user(ADMIN), f"/api/teams/{team_id}/todos")
    assert body["last_closed_week"] == LAST_CLOSED_WEEK
    assert body["completion"] == completion
    assert body["completion"] == oracle_report()["teams"][team_id]["todo_completion"][LAST_CLOSED_WEEK]
    if completion is not None:
        assert isinstance(body["completion"]["rate_percent"], int)
        assert isinstance(body["completion"]["meets_target"], bool)


# ---------------------------------------------------------------------------
# API-39: done / undo
# ---------------------------------------------------------------------------
def _todos(client: httpx.Client) -> dict[str, Any]:
    return dict(get_ok(client, "/api/teams/team_lead/todos"))


def test_API_39_mark_done_and_undo(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    t0 = server_now()
    r = blake.patch("/api/teams/team_lead/todos/t31", json={"done": True})
    t1 = server_now()
    assert r.status_code == 200, r.text
    done = r.json()
    assert_between(done["done_at"], t0, t1)
    assert done["overdue"] is False
    assert pick(done, TODO_KEYS) | {"done_at": None, "overdue": True} == expected_todo("t31")
    listed = {t["id"]: t for t in _todos(blake)["todos"]}
    assert listed["t31"] == done
    assert _todos(blake)["completion"] == {"due": 10, "done": 9, "rate_percent": 90, "meets_target": True}

    r = blake.patch("/api/teams/team_lead/todos/t31", json={"done": False})
    assert r.status_code == 200, r.text
    assert r.json()["done_at"] is None and r.json()["overdue"] is True
    assert pick(r.json(), TODO_KEYS) == expected_todo("t31")


def test_API_39_done_at_follows_the_pinned_clock(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    pinned = ts(set_clock("2026-11-11T20:30:00Z"))
    r = blake.patch("/api/teams/team_lead/todos/t32", json={"done": True})
    after = server_now()
    assert r.status_code == 200, r.text
    assert_between(r.json()["done_at"], pinned, after)


def test_API_39_undo_and_late_redo_change_the_completion_rate(as_user: AsUser) -> None:
    """t21 was due Nov 3. Undo -> 8/10. Re-done today (Nov 11) is after its due week: still 8/10 (RULE-2)."""
    blake = as_user(TM_LEAD_2)
    r = blake.patch("/api/teams/team_lead/todos/t21", json={"done": False})
    assert r.status_code == 200, r.text
    assert r.json()["overdue"] is True
    eight = {"due": 10, "done": 8, "rate_percent": 80, "meets_target": False}
    assert _todos(blake)["completion"] == eight
    r = blake.patch("/api/teams/team_lead/todos/t21", json={"done": True})
    assert r.status_code == 200 and r.json()["done_at"] is not None
    assert _todos(blake)["completion"] == eight, "done after its due week counts as not done"


# ---------------------------------------------------------------------------
# API-40: rocks
# ---------------------------------------------------------------------------
def expected_rocks(team_id: str, now: str = SEED_NOW) -> list[dict]:
    report = oracle_report(now)["teams"][team_id]["rocks"]
    out = []
    for rock_id in sorted(report):
        r = ROCKS[rock_id]
        milestones = sorted(
            (m for m in SEED["milestones"] if m["rock_id"] == rock_id), key=lambda m: (m["due_date"], m["id"])
        )
        out.append(
            {
                "id": rock_id,
                "title": r["title"],
                "owner": user_ref(r["owner_id"]),
                "quarter": r["quarter"],
                "status": report[rock_id]["status"],
                "progress_percent": report[rock_id]["progress_percent"],
                "milestones": [
                    {"id": m["id"], "title": m["title"], "due_date": m["due_date"], "done": m["done"]}
                    for m in milestones
                ],
            }
        )
    return out


ROCK_KEYS = ("id", "title", "owner", "quarter", "status", "progress_percent", "milestones")


def _rocks(client: httpx.Client, team_id: str) -> list[dict]:
    rocks = get_ok(client, f"/api/teams/{team_id}/rocks")
    for r in rocks:
        r["milestones"] = [pick(m, ("id", "title", "due_date", "done")) for m in r["milestones"]]
    return [pick(r, ROCK_KEYS) for r in rocks]


def test_API_40_leadership_rocks(as_user: AsUser) -> None:
    rocks = _rocks(as_user(TM_LEAD_2), LEAD)
    assert [(r["id"], r["status"], r["progress_percent"]) for r in rocks] == [
        ("r1", "on_track", 33),
        ("r2", "off_track", 13),
        ("r3", "complete", 100),
        ("r4", "off_track", 0),
        ("r5", "on_track", 0),
    ]
    assert rocks == expected_rocks(LEAD)
    r2 = rocks[1]
    assert len(r2["milestones"]) == 8
    shortlist = [m for m in r2["milestones"] if m["title"] == "Shortlist of 5"][0]
    assert shortlist == {"id": "ms5", "title": "Shortlist of 5", "due_date": "2026-11-10", "done": False}
    assert rocks[0]["milestones"][1] == {
        "id": "ms2",
        "title": "Portal beta",
        "due_date": "2026-11-11",
        "done": False,
    }
    assert all(r["quarter"] == "2026-Q4" for r in rocks)


@pytest.mark.parametrize(("team_id", "ids"), [(SALES, ["r6"]), (OPS, ["r7"])])
def test_API_40_other_teams_rocks(as_user: AsUser, team_id: str, ids: list[str]) -> None:
    rocks = _rocks(as_user(ADMIN), team_id)
    assert [r["id"] for r in rocks] == ids
    assert rocks == expected_rocks(team_id)


def test_API_40_rocks_are_for_the_current_quarter_only(anon: httpx.Client) -> None:
    reset_stack("2027-01-05T15:00:00Z")  # 2027-Q1: no seeded Rocks (INT-12)
    with http_client() as c:
        login(c, ADMIN)
        for team_id in (LEAD, SALES, OPS):
            assert get_ok(c, f"/api/teams/{team_id}/rocks") == []


# ---------------------------------------------------------------------------
# API-41: the Team page endpoints agree with the oracle at other pinned instants
# ---------------------------------------------------------------------------
def _quarter_of_local_date(now: str) -> str:
    """Calendar quarter of now's date in company time, computed independently of the app."""
    local = datetime.fromisoformat(now.replace("Z", "+00:00")).astimezone(ZoneInfo("America/Chicago")).date()
    return f"{local.year}-Q{(local.month - 1) // 3 + 1}"


@pytest.mark.parametrize(
    "now",
    [
        pytest.param("2026-11-11T05:59:00Z", id="local_nov10_late_evening"),
        pytest.param("2026-11-11T06:00:00Z", id="local_nov11_midnight"),
        pytest.param("2026-11-16T05:59:00Z", id="sunday_2359_cst_still_week_nov9"),
        pytest.param("2026-11-16T06:00:00Z", id="monday_0000_cst_week_nov16"),
        pytest.param("2026-12-31T23:00:00Z", id="new_year_eve_local"),
        pytest.param("2027-01-05T15:00:00Z", id="next_quarter"),
    ],
)
def test_API_41_team_page_values_match_oracle_at(anon: httpx.Client, now: str) -> None:
    reset_stack(now)
    report = oracle_report(now)
    with http_client() as admin:
        login(admin, ADMIN)
        assert server_ts(get_ok(admin, "/api/clock")["now"]) >= ts(now)
        for team_id in (LEAD, SALES, OPS):
            expected = report["teams"][team_id]
            sc = get_ok(admin, f"/api/teams/{team_id}/scorecard")
            assert _check_scorecard(sc, team_id, now) == 13 * len(expected["measurable_status"])

            todos = get_ok(admin, f"/api/teams/{team_id}/todos")
            assert todos["last_closed_week"] == sc["last_closed_week"]
            assert todos["completion"] == expected["todo_completion"][sc["last_closed_week"]]
            assert sorted(t["id"] for t in todos["todos"] if t["overdue"]) == expected["overdue_todos"]

            # The page shows the current quarter's Rocks (RK-1); the report lists every Rock (INT-12).
            rocks = get_ok(admin, f"/api/teams/{team_id}/rocks")
            quarter = _quarter_of_local_date(now)
            assert {
                r["id"]: {"status": r["status"], "progress_percent": r["progress_percent"]} for r in rocks
            } == {rid: v for rid, v in expected["rocks"].items() if ROCKS[rid]["quarter"] == quarter}

            issues = get_ok(admin, f"/api/teams/{team_id}/issues")
            assert [i["id"] for i in issues] == expected["issue_order"]


def test_API_41_plan_values_at_week_boundary(anon: httpx.Client) -> None:
    """By hand: at Mon Nov 16 00:00 CST the window is Aug 24..Nov 16; ms2 (due Nov 11) puts r1 off track."""
    reset_stack("2026-11-16T06:00:00Z")
    with http_client() as c:
        login(c, TM_LEAD_2)
        sc = get_ok(c, "/api/teams/team_lead/scorecard")
        assert (sc["weeks"][0], sc["weeks"][-1], sc["last_closed_week"]) == (
            "2026-08-24",
            "2026-11-16",
            "2026-11-09",
        )
        overdue = sorted(t["id"] for t in get_ok(c, "/api/teams/team_lead/todos")["todos"] if t["overdue"])
        assert overdue == ["t12", "t30", "t31", "t32"]
        rocks = {r["id"]: r["status"] for r in get_ok(c, "/api/teams/team_lead/rocks")}
        assert rocks["r1"] == "off_track"
    reset_stack("2026-11-11T05:59:00Z")
    with http_client() as c:
        login(c, TM_LEAD_2)
        overdue = sorted(t["id"] for t in get_ok(c, "/api/teams/team_lead/todos")["todos"] if t["overdue"])
        assert overdue == ["t12"], "it is still Nov 10 in Chicago, so t31 (due Nov 10) is not overdue"


# ---------------------------------------------------------------------------
# API-42: timestamps follow the live clock (INT-2 consistency, INT-4)
# ---------------------------------------------------------------------------
def test_API_42_issue_created_after_clock_advance_is_later(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    first = casey.post("/api/teams/team_lead/issues", json={"title": "First"}).json()
    advanced = ts(advance_clock(3600))
    second = casey.post("/api/teams/team_lead/issues", json={"title": "Second"}).json()
    gap = ts(second["created_at"]) - ts(first["created_at"])
    assert timedelta(seconds=3600) <= gap <= timedelta(seconds=3600 + 30), gap
    assert ts(second["created_at"]) >= advanced - timedelta(seconds=1)
    order = [i["id"] for i in get_ok(casey, "/api/teams/team_lead/issues")]
    assert order[-2:] == [first["id"], second["id"]], "no priority: oldest first"


def test_API_42_todo_created_after_clock_advance_is_later(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    first = casey.post(
        "/api/teams/team_lead/issues/i3/todos", json={"title": "A", "owner_id": TM_LEAD}
    ).json()
    advance_clock(7200)
    second = casey.post(
        "/api/teams/team_lead/issues/i3/todos", json={"title": "B", "owner_id": TM_LEAD}
    ).json()
    assert ts(second["created_at"]) - ts(first["created_at"]) >= timedelta(seconds=7200)
    assert first["due_date"] == second["due_date"] == "2026-11-18"
    ids = [t["id"] for t in get_ok(casey, "/api/teams/team_lead/todos")["todos"]]
    assert ids[-2:] == [first["id"], second["id"]], "same due date: created_at decides"


def test_API_42_reference_data_unaffected_by_clock(as_user: AsUser) -> None:
    """Sanity: measurable names come from the seed regardless of the clock."""
    advance_clock(86400)
    sc = get_ok(as_user(TM_LEAD), "/api/teams/team_lead/scorecard")
    assert [m["name"] for m in sc["measurables"]] == [MEASURABLES[f"m{k}"]["name"] for k in range(1, 6)]
