"""Input validation at the API: API-11..14 (AUTH-5, IS-3..IS-6, SC-2, INT-6, INT-9)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from .helpers import (
    ADMIN,
    LEAD,
    LEAD_MEETING_PATHS,
    SALES,
    TM_LEAD,
    TM_LEAD_2,
    TM_LEAD_3,
    TM_SALES,
    assert_between,
    assert_error,
    get_ok,
    reset_stack,
    server_now,
    team_snapshot,
    user_ref,
)

pytestmark = pytest.mark.api

AsUser = Callable[[str], httpx.Client]


# ---------------------------------------------------------------------------
# API-11: invalid Issue / solve / score input -> 422, nothing written
# ---------------------------------------------------------------------------
INVALID_WRITES: list[Any] = [
    pytest.param("POST", "/api/teams/team_lead/issues", {"title": ""}, id="issue_empty_title"),
    pytest.param("POST", "/api/teams/team_lead/issues", {"title": "   "}, id="issue_whitespace_title"),
    pytest.param("POST", "/api/teams/team_lead/issues", {}, id="issue_missing_title"),
    pytest.param("POST", "/api/teams/team_lead/issues", {"title": "x" * 201}, id="issue_title_201_chars"),
    pytest.param(
        "POST", "/api/teams/team_lead/issues", {"title": "Valid", "priority": 0}, id="issue_priority_0"
    ),
    pytest.param(
        "POST", "/api/teams/team_lead/issues", {"title": "Valid", "priority": 6}, id="issue_priority_6"
    ),
    pytest.param(
        "POST", "/api/teams/team_lead/issues", {"title": "Valid", "priority": "x"}, id="issue_priority_x"
    ),
    pytest.param(
        "POST",
        "/api/teams/team_lead/issues",
        {"title": "Valid", "priority": 2.5},
        id="issue_priority_fraction",
    ),
    pytest.param("PATCH", "/api/teams/team_lead/issues/i4", {"priority": 0}, id="patch_priority_0"),
    pytest.param("PATCH", "/api/teams/team_lead/issues/i4", {"priority": 6}, id="patch_priority_6"),
    pytest.param("PATCH", "/api/teams/team_lead/issues/i4", {"priority": "x"}, id="patch_priority_x"),
    pytest.param("POST", "/api/teams/team_lead/issues/i1/solve", {}, id="solve_without_note"),
    pytest.param("POST", "/api/teams/team_lead/issues/i1/solve", {"note": ""}, id="solve_empty_note"),
    pytest.param("POST", "/api/teams/team_lead/issues/i1/solve", {"note": "  \n "}, id="solve_blank_note"),
    pytest.param("POST", "/api/teams/team_lead/issues/i1/solve", {"note": "n" * 2001}, id="solve_note_2001"),
    pytest.param(
        "PUT",
        "/api/teams/team_lead/measurables/m1/scores/2026-11-09",
        {"value": "abc"},
        id="score_non_numeric",
    ),
    pytest.param(
        "PUT", "/api/teams/team_lead/measurables/m1/scores/2026-11-09", {"value": [1]}, id="score_list"
    ),
    pytest.param(
        "POST", "/api/teams/team_lead/issues/i3/todos", {"title": "", "owner_id": "u4"}, id="todo_empty_title"
    ),
    pytest.param(
        "POST",
        "/api/teams/team_lead/issues/i3/todos",
        {"title": "  ", "owner_id": "u4"},
        id="todo_blank_title",
    ),
    pytest.param("POST", "/api/teams/team_lead/issues/i3/todos", {"title": "Valid"}, id="todo_missing_owner"),
    pytest.param("PATCH", "/api/teams/team_lead/todos/t31", {"done": "maybe"}, id="todo_done_not_bool"),
    pytest.param("PATCH", "/api/teams/team_lead/todos/t31", {}, id="todo_done_missing"),
]


@pytest.mark.parametrize(("method", "path", "body"), INVALID_WRITES)
def test_API_11_invalid_input_is_422_and_nothing_is_written(
    as_user: AsUser, method: str, path: str, body: dict
) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)
    assert_error(blake.request(method, path, json=body), 422, "validation_error")
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before


def test_API_11_malformed_json_body_is_422(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)
    r = blake.post(
        "/api/teams/team_lead/issues", content=b"{not json", headers={"Content-Type": "application/json"}
    )
    assert_error(r, 422, "validation_error")
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before


def test_API_11_boundary_lengths_are_accepted_and_trimmed(as_user: AsUser) -> None:
    """Positive control for the 422s above: 200-char title and 2000-char note are valid; input is trimmed."""
    blake = as_user(TM_LEAD_2)
    r = blake.post("/api/teams/team_lead/issues", json={"title": "  " + "t" * 200 + "  ", "priority": 5})
    assert r.status_code == 201, r.text
    assert r.json()["title"] == "t" * 200 and r.json()["priority"] == 5
    r = blake.post("/api/teams/team_lead/issues/i1/solve", json={"note": " " + "n" * 2000 + " "})
    assert r.status_code == 200, r.text
    assert r.json()["resolution_note"] == "n" * 2000


# ---------------------------------------------------------------------------
# API-12: To-Do owner must be an allowed owner of the team (INT-6)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("caller", "team", "issue", "owner", "why"),
    [
        pytest.param(TM_LEAD, LEAD, "i3", "u5", "Observer of Leadership", id="lead_observer_u5"),
        pytest.param(TM_LEAD, LEAD, "i3", "u6", "Team Member not in Leadership", id="lead_outsider_u6"),
        pytest.param(TM_LEAD, LEAD, "i3", "u_nope", "unknown user", id="lead_unknown_user"),
        pytest.param(TM_SALES, SALES, "i8", "u7", "Observer of Sales", id="sales_observer_u7"),
        pytest.param(TM_SALES, SALES, "i8", "u3", "Team Member not in Sales", id="sales_outsider_u3"),
    ],
)
def test_API_12_disallowed_todo_owner_is_422(
    as_user: AsUser, caller: str, team: str, issue: str, owner: str, why: str
) -> None:
    client = as_user(caller)
    before = team_snapshot(client, team)
    r = client.post(
        f"/api/teams/{team}/issues/{issue}/todos", json={"title": "Owner probe", "owner_id": owner}
    )
    assert_error(r, 422, "validation_error")
    assert team_snapshot(client, team) == before, why


@pytest.mark.parametrize("caller", [TM_SALES, ADMIN], ids=["by_u6", "by_admin"])
def test_API_12_admin_non_member_is_an_allowed_owner_in_sales(as_user: AsUser, caller: str) -> None:
    client = as_user(caller)
    r = client.post(
        "/api/teams/team_sales/issues/i8/todos", json={"title": "Admin owns this", "owner_id": ADMIN}
    )
    assert r.status_code == 201, r.text
    assert r.json()["owner"] == user_ref(ADMIN)
    assert r.json()["team_id"] == SALES
    todos = get_ok(as_user(TM_SALES), "/api/teams/team_sales/todos")["todos"]
    assert [t["id"] for t in todos] == ["t40", r.json()["id"]]


@pytest.mark.parametrize("owner", [ADMIN, TM_LEAD_2, TM_LEAD, TM_LEAD_3])
def test_API_12_every_owner_candidate_is_accepted_in_leadership(as_user: AsUser, owner: str) -> None:
    r = as_user(TM_LEAD_2).post(
        "/api/teams/team_lead/issues/i3/todos", json={"title": f"Owned by {owner}", "owner_id": owner}
    )
    assert r.status_code == 201, r.text
    assert r.json()["owner"] == user_ref(owner)


# ---------------------------------------------------------------------------
# API-13: Add To-Do from an Issue: due today + 7, linked to the Issue
# ---------------------------------------------------------------------------
def test_API_13_add_todo_from_issue_due_in_7_days_and_linked(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    t0 = server_now()
    r = blake.post(
        "/api/teams/team_lead/issues/i3/todos",
        json={"title": "  Draft weekend rota  ", "owner_id": TM_LEAD_3},
    )
    t1 = server_now()
    assert r.status_code == 201, r.text
    todo = r.json()
    assert todo["title"] == "Draft weekend rota"
    assert todo["team_id"] == LEAD
    assert todo["owner"] == user_ref(TM_LEAD_3)
    assert todo["due_date"] == "2026-11-18"
    assert todo["done_at"] is None
    assert todo["overdue"] is False
    assert todo["source_issue"] == {"id": "i3", "title": "Support coverage on weekends"}
    assert_between(todo["created_at"], t0, t1)

    listed = get_ok(blake, "/api/teams/team_lead/todos")["todos"]
    assert [t for t in listed if t["id"] == todo["id"]] == [todo]
    # due Nov 18 sorts after the latest seeded due date (t32, Nov 13)
    assert listed[-1]["id"] == todo["id"]
    # the Issue itself is unchanged (still unsolved, same priority)
    assert [i["id"] for i in get_ok(blake, "/api/teams/team_lead/issues")] == ["i2", "i1", "i5", "i3", "i4"]


def test_API_13_due_date_uses_company_today_not_utc_date(as_user: AsUser) -> None:
    """At 2026-11-12T05:30Z it is still Nov 11 in Chicago, so due = Nov 18 (a UTC date would give Nov 19)."""
    reset_stack("2026-11-12T05:30:00Z")
    r = as_user(TM_LEAD_2).post(
        "/api/teams/team_lead/issues/i3/todos", json={"title": "Late-night follow-up", "owner_id": TM_LEAD_2}
    )
    assert r.status_code == 201, r.text
    assert r.json()["due_date"] == "2026-11-18"


# ---------------------------------------------------------------------------
# API-14: scores: last write wins; only Mondays in the 13-week window, not the future (INT-9)
# ---------------------------------------------------------------------------
def _cell(client: httpx.Client, measurable: str, week: str) -> dict:
    sc = get_ok(client, "/api/teams/team_lead/scorecard")
    m = [x for x in sc["measurables"] if x["id"] == measurable][0]
    return [c for c in m["cells"] if c["week_start"] == week][0]


def test_API_14_last_write_wins(as_user: AsUser) -> None:
    blake, casey = as_user(TM_LEAD_2), as_user(TM_LEAD)
    path = "/api/teams/team_lead/measurables/m1/scores/2026-11-09"
    r1 = blake.put(path, json={"value": 12})
    assert r1.status_code == 200, r1.text
    assert r1.json() == {"measurable_id": "m1", "week_start": "2026-11-09", "value": 12, "status": "on_track"}
    r2 = casey.put(path, json={"value": 9})
    assert r2.status_code == 200, r2.text
    assert r2.json() == {"measurable_id": "m1", "week_start": "2026-11-09", "value": 9, "status": "off_track"}
    assert _cell(blake, "m1", "2026-11-09") == r2.json()


@pytest.mark.parametrize(
    "week",
    [
        pytest.param("2026-11-16", id="next_week_future"),
        pytest.param("2027-01-04", id="far_future"),
        pytest.param("2026-08-10", id="one_week_before_window"),
        pytest.param("2025-11-10", id="last_year"),
        pytest.param("2026-11-10", id="tuesday_not_monday"),
        pytest.param("2026-11-15", id="sunday_not_monday"),
        pytest.param("2026-13-02", id="invalid_date"),
    ],
)
def test_API_14_score_week_outside_window_or_future_is_422(as_user: AsUser, week: str) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)
    r = blake.put(f"/api/teams/team_lead/measurables/m1/scores/{week}", json={"value": 12})
    assert_error(r, 422, "validation_error")
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before


@pytest.mark.parametrize(
    ("week", "value", "status"),
    [
        pytest.param("2026-08-17", 9, "off_track", id="first_week_of_window"),
        pytest.param("2026-11-09", 10, "on_track", id="current_week"),
    ],
)
def test_API_14_window_edges_are_editable(as_user: AsUser, week: str, value: int, status: str) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put(f"/api/teams/team_lead/measurables/m1/scores/{week}", json={"value": value})
    assert r.status_code == 200, r.text
    assert r.json() == {"measurable_id": "m1", "week_start": week, "value": value, "status": status}
    assert _cell(blake, "m1", week) == r.json()


def test_API_14_measurable_of_other_team_is_404(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)  # member of Leadership and Sales, so use Ops' m7 through Leadership
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)
    assert_error(
        blake.put("/api/teams/team_lead/measurables/m7/scores/2026-11-09", json={"value": 1}),
        404,
        "not_found",
    )
    assert_error(
        blake.put("/api/teams/team_lead/measurables/m6/scores/2026-11-09", json={"value": 1}),
        404,
        "not_found",
    )
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before
