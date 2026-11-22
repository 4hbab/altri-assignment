"""Make it an Issue: API-03..06 (SC-3, RULE-8, INT-8)."""

from __future__ import annotations

import pytest

from .helpers import (
    ISSUE_KEYS,
    LEAD,
    LEAD_MEETING_PATHS,
    SALES,
    TM_LEAD,
    TM_LEAD_2,
    TM_SALES,
    AsUser,
    assert_between,
    assert_error,
    expected_issue,
    get_ok,
    pick,
    run_concurrently,
    server_now,
    team_snapshot,
    user_ref,
)

pytestmark = pytest.mark.api


def make_issue_path(team: str, measurable: str, week: str) -> str:
    return f"/api/teams/{team}/measurables/{measurable}/scores/{week}/issue"


def linked_unsolved(issues: list[dict], measurable: str, week: str) -> list[dict]:
    return [
        i
        for i in issues
        if i["source"] and i["source"]["measurable_id"] == measurable and i["source"]["week_start"] == week
    ]


# ---------------------------------------------------------------------------
# API-03: concurrent clicks return one Issue
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("team", "measurable", "week", "users", "title", "unsolved_before"),
    [
        pytest.param(
            SALES,
            "m6",
            "2026-11-02",
            [TM_SALES, TM_LEAD_2],
            "Qualified leads, week of Nov 2",
            1,
            id="sales_m6_nov2_plan_case",
        ),
        pytest.param(
            LEAD,
            "m3",
            "2026-11-02",
            [TM_LEAD, TM_LEAD_2],
            "Avg first response, week of Nov 2",
            5,
            id="lead_m3_nov2",
        ),
    ],
)
def test_API_03_concurrent_make_it_an_issue_returns_one_issue(
    as_user: AsUser, team: str, measurable: str, week: str, users: list[str], title: str, unsolved_before: int
) -> None:
    n = 20
    caller_of = [users[k % len(users)] for k in range(n)]
    clients = [as_user(u) for u in caller_of]  # one client (own connection pool and cookie) per thread
    path = make_issue_path(team, measurable, week)
    assert len(get_ok(clients[0], f"/api/teams/{team}/issues")) == unsolved_before

    responses = run_concurrently([lambda c=c: c.post(path) for c in clients])

    statuses = [r.status_code for r in responses]
    assert all(s in (200, 201) for s in statuses), [(r.status_code, r.text) for r in responses]
    assert statuses.count(201) == 1, f"exactly one request may create the Issue: {statuses}"
    bodies = [r.json() for r in responses]
    issue_ids = {b["id"] for b in bodies}
    assert len(issue_ids) == 1, f"all responses must carry the same Issue: {issue_ids}"
    winner = statuses.index(201)
    assert bodies[winner]["owner"] == user_ref(caller_of[winner]), "owned by the user whose click created it"
    assert all(b["owner"] == bodies[winner]["owner"] for b in bodies)
    assert all(b["title"] == title for b in bodies)

    unsolved = get_ok(clients[0], f"/api/teams/{team}/issues")
    linked = linked_unsolved(unsolved, measurable, week)
    assert [i["id"] for i in linked] == [bodies[0]["id"]], "exactly one linked row exists"
    assert len(unsolved) == unsolved_before + 1


# ---------------------------------------------------------------------------
# API-04: an existing unsolved linked Issue is returned (200, not 201)
# ---------------------------------------------------------------------------
def test_API_04_existing_unsolved_issue_i5_is_returned(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    before = team_snapshot(casey, LEAD, LEAD_MEETING_PATHS)
    r = casey.post(make_issue_path(LEAD, "m1", "2026-11-02"))
    assert r.status_code == 200, r.text
    assert pick(r.json(), ISSUE_KEYS) == expected_issue("i5")
    assert r.json()["owner"] == user_ref("u2"), "the existing Issue keeps its owner (Blake), not the clicker"
    assert team_snapshot(casey, LEAD, LEAD_MEETING_PATHS) == before, "nothing is created or changed"
    assert [i["id"] for i in get_ok(casey, "/api/teams/team_lead/issues")] == ["i2", "i1", "i5", "i3", "i4"]


def test_API_04_existing_issue_is_returned_even_after_the_cell_went_on_track(as_user: AsUser) -> None:
    """The unsolved linked Issue is returned whatever the cell's status is now (brief 2.5/2.6); the
    off-track and week rules apply only to creating a new Issue (API-06)."""
    blake = as_user(TM_LEAD_2)
    r = blake.put("/api/teams/team_lead/measurables/m1/scores/2026-11-02", json={"value": 12})
    assert r.status_code == 200 and r.json()["status"] == "on_track", r.text
    r = blake.post(make_issue_path(LEAD, "m1", "2026-11-02"))
    assert r.status_code == 200, r.text
    assert r.json() == expected_issue("i5")
    # nothing was created
    assert [i["id"] for i in get_ok(blake, "/api/teams/team_lead/issues")] == ["i2", "i1", "i5", "i3", "i4"]


# ---------------------------------------------------------------------------
# API-05: a SOLVED linked Issue does not block a new one
# ---------------------------------------------------------------------------
def test_API_05_solved_linked_issue_i6_does_not_block_a_new_one(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    t0 = server_now()
    r = casey.post(make_issue_path(LEAD, "m4", "2026-10-26"))
    t1 = server_now()
    assert r.status_code == 201, r.text
    issue = r.json()
    assert issue["id"] != "i6" and issue["id"] not in {"i1", "i2", "i3", "i4", "i5", "i7", "i8", "i9"}
    assert issue["title"] == "Payroll runs, week of Oct 26"
    assert issue["team_id"] == LEAD
    assert issue["owner"] == user_ref(TM_LEAD)
    assert issue["priority"] is None
    assert issue["solved_at"] is None and issue["resolution_note"] is None
    assert issue["source"] == {
        "measurable_id": "m4",
        "measurable_name": "Payroll runs",
        "week_start": "2026-10-26",
    }
    assert_between(issue["created_at"], t0, t1)

    unsolved = get_ok(casey, "/api/teams/team_lead/issues")
    assert [i["id"] for i in unsolved] == ["i2", "i1", "i5", "i3", "i4", issue["id"]]
    solved = get_ok(casey, "/api/teams/team_lead/issues?status=solved")
    assert [i["id"] for i in solved] == ["i6", "i7"], "the solved i6 is untouched"
    assert solved[0]["source"] == expected_issue("i6")["source"]

    # a second click now returns the new unsolved one
    again = casey.post(make_issue_path(LEAD, "m4", "2026-10-26"))
    assert again.status_code == 200, again.text
    assert again.json()["id"] == issue["id"]


def test_API_05_after_solving_the_linked_issue_a_new_one_is_created(as_user: AsUser) -> None:
    """RULE-8 edge case via the API: solve i5, then Make it an Issue on (m1, Nov 2) creates a new Issue."""
    casey = as_user(TM_LEAD)
    r = casey.post("/api/teams/team_lead/issues/i5/solve", json={"note": "Pipeline review booked"})
    assert r.status_code == 200, r.text
    created = casey.post(make_issue_path(LEAD, "m1", "2026-11-02"))
    assert created.status_code == 201, created.text
    assert created.json()["id"] != "i5"
    assert created.json()["title"] == "New deals closed, week of Nov 2"
    assert created.json()["owner"] == user_ref(TM_LEAD)


# ---------------------------------------------------------------------------
# API-06: only off-track cells qualify; other teams' cells are invisible
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("measurable", "week", "why"),
    [
        pytest.param("m2", "2026-11-02", "on_track (3.0, boundary of at most 3)", id="on_track"),
        pytest.param("m5", "2026-11-09", "on_track (520 in the current week)", id="on_track_current_week"),
        pytest.param("m1", "2026-11-09", "pending (current week, no score)", id="pending"),
        pytest.param("m1", "2026-11-16", "future week", id="future"),
        pytest.param("m1", "2026-11-03", "not a Monday", id="not_monday"),
        pytest.param("m1", "not-a-date", "not a date", id="not_a_date"),
    ],
)
def test_API_06_make_it_an_issue_on_non_off_track_cell_is_422(
    as_user: AsUser, measurable: str, week: str, why: str
) -> None:
    casey = as_user(TM_LEAD)
    before = team_snapshot(casey, LEAD, LEAD_MEETING_PATHS)
    assert_error(casey.post(make_issue_path(LEAD, measurable, week)), 422, "validation_error")
    assert team_snapshot(casey, LEAD, LEAD_MEETING_PATHS) == before, why


def test_API_06_make_it_an_issue_on_other_team_cell_is_404(as_user: AsUser) -> None:
    casey, finley = as_user(TM_LEAD), as_user(TM_SALES)
    sales_before = team_snapshot(finley, SALES)
    lead_before = team_snapshot(casey, LEAD, LEAD_MEETING_PATHS)
    # m6 / Nov 2 is off track (46 < 50) but belongs to Sales
    r_via_sales = casey.post(make_issue_path(SALES, "m6", "2026-11-02"))
    r_via_lead = casey.post(make_issue_path(LEAD, "m6", "2026-11-02"))
    assert_error(r_via_sales, 404, "not_found")
    assert_error(r_via_lead, 404, "not_found")
    assert team_snapshot(finley, SALES) == sales_before
    assert team_snapshot(casey, LEAD, LEAD_MEETING_PATHS) == lead_before


def test_API_06_off_track_closed_week_without_score_qualifies(as_user: AsUser) -> None:
    """m5 / Oct 19 has no score in a closed week, so it is off track and can become an Issue."""
    dana = as_user("u4")
    r = dana.post(make_issue_path(LEAD, "m5", "2026-10-19"))
    assert r.status_code == 201, r.text
    assert r.json()["title"] == "Cash on hand, week of Oct 19"
    assert r.json()["owner"] == user_ref("u4")
