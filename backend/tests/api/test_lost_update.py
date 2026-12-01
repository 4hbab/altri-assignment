"""Lost-update protection for scores and Issue priority: API-52..55 (BONUS-2, INT-21; SC-2, IS-4, INT-20).

A write may carry the value its author last saw (`expected` for a score, `expected_priority` for an
Issue). When the key is present (an explicit `null` means "I saw an empty cell / no priority") the write
applies only if the stored value still equals it, in one conditional statement; otherwise 409 `conflict`
with the current value in `details.current`, nothing written and nothing broadcast. Without the key the
write is last-write-wins exactly as before (SC-2).
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from .helpers import (
    LEAD,
    LEAD_MEETING_PATHS,
    OBS_LEAD,
    TM_LEAD,
    TM_LEAD_2,
    TM_LEAD_3,
    TM_OPS,
    TM_SALES,
    AsUser,
    assert_error,
    get_ok,
    is_team_event,
    run_concurrently,
    score_cell,
    stored_score,
    team_snapshot,
    ws_assert_silent,
    ws_drain,
    ws_wait_for,
)

pytestmark = pytest.mark.api

SYNC_BUDGET_S = 1.0

# m1 "New deals closed" (at_least 10): Nov 2 = 8 (off track), Nov 9 (current week) has no score.
M1_SCORED = "/api/teams/team_lead/measurables/m1/scores/2026-11-02"
M1_EMPTY = "/api/teams/team_lead/measurables/m1/scores/2026-11-09"
# m2 "Customer churn" (at_most 3.0, decimals): Nov 2 = 3.0
M2_SCORED = "/api/teams/team_lead/measurables/m2/scores/2026-11-02"


SOLVED_MESSAGE = "This Issue is solved; its priority can no longer change"  # INT-20, unchanged


def stale_score_message(shown: str) -> str:
    return f"Someone else changed this score (it is now {shown}); your value was not saved"


def stale_priority_message(shown: str) -> str:
    return f"Someone else changed this Issue's priority (it now has {shown}); your change was not saved"


def cell(measurable: str, week: str, value: Any, status: str) -> dict[str, Any]:
    return {"measurable_id": measurable, "week_start": week, "value": value, "status": status}


def assert_stale(r: httpx.Response, current: dict[str, Any]) -> dict[str, Any]:
    body = assert_error(r, 409, "conflict")
    assert body["error"]["details"] == {"current": current}, body
    return body


def issue(client: httpx.Client, issue_id: str) -> dict[str, Any]:
    found = [i for i in get_ok(client, "/api/teams/team_lead/issues?status=unsolved") if i["id"] == issue_id]
    found += [i for i in get_ok(client, "/api/teams/team_lead/issues?status=solved") if i["id"] == issue_id]
    assert len(found) == 1, issue_id
    return found[0]


# ---------------------------------------------------------------------------
# API-52: score with `expected`: matching -> 200, stale -> 409 with the current cell, nothing written
# ---------------------------------------------------------------------------
def test_API_52_score_matching_expected_saves(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put(M1_SCORED, json={"value": 11, "expected": 8})
    assert r.status_code == 200, r.text
    assert r.json() == cell("m1", "2026-11-02", 11, "on_track")
    assert stored_score("m1", "2026-11-02") == "11.0000"
    assert score_cell(blake, "m1", "2026-11-02") == r.json()


def test_API_52_score_stale_expected_is_409_and_unchanged(as_user: AsUser) -> None:
    blake, casey = as_user(TM_LEAD_2), as_user(TM_LEAD)
    assert casey.put(M1_SCORED, json={"value": 12, "expected": 8}).status_code == 200  # Casey saves first
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)

    r = blake.put(M1_SCORED, json={"value": 9, "expected": 8})  # Blake still saw 8

    body = assert_stale(r, cell("m1", "2026-11-02", 12, "on_track"))
    assert body["error"]["message"] == stale_score_message("12"), "the message names the current value"
    assert stored_score("m1", "2026-11-02") == "12.0000"
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before


def test_API_52_score_expected_compares_as_decimals(as_user: AsUser) -> None:
    """3.0 stored; `3`, `3.0` and `3.00000` all name the same value (numeric comparison, not text)."""
    blake = as_user(TM_LEAD_2)
    for k, (expected, value) in enumerate([(3, "3.5"), ("3.5000", "2.5"), ("2.50000", "3.0")]):
        raw = f'{{"value": {value}, "expected": {expected}}}'
        r = blake.put(M2_SCORED, content=raw, headers={"Content-Type": "application/json"})
        assert r.status_code == 200, (k, r.text)
    assert stored_score("m2", "2026-11-02") == "3.0000"
    r = blake.put(
        M2_SCORED, content='{"value": 4, "expected": 3.0001}', headers={"Content-Type": "application/json"}
    )
    assert_stale(r, cell("m2", "2026-11-02", 3.0, "on_track"))


def test_API_52_score_same_value_with_matching_expected_is_200(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put(M1_SCORED, json={"value": 8, "expected": 8})
    assert r.status_code == 200, r.text
    assert r.json() == cell("m1", "2026-11-02", 8, "off_track")


# ---------------------------------------------------------------------------
# API-52b: `expected: null` means "I saw an empty cell"
# ---------------------------------------------------------------------------
def test_API_52b_expected_null_on_an_empty_cell_inserts(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put(M1_EMPTY, json={"value": 10, "expected": None})
    assert r.status_code == 200, r.text
    assert r.json() == cell("m1", "2026-11-09", 10, "on_track")
    assert stored_score("m1", "2026-11-09") == "10.0000"


def test_API_52b_expected_null_against_an_existing_score_is_409(as_user: AsUser) -> None:
    blake, casey = as_user(TM_LEAD_2), as_user(TM_LEAD)
    assert casey.put(M1_EMPTY, json={"value": 12}).status_code == 200
    r = blake.put(M1_EMPTY, json={"value": 9, "expected": None})
    assert_stale(r, cell("m1", "2026-11-09", 12, "on_track"))
    assert stored_score("m1", "2026-11-09") == "12.0000"
    # and a seeded score is not "empty" either
    assert_stale(
        blake.put(M1_SCORED, json={"value": 9, "expected": None}), cell("m1", "2026-11-02", 8, "off_track")
    )
    assert stored_score("m1", "2026-11-02") == "8.0000"


def test_API_52b_expected_number_against_an_empty_cell_is_409(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put(M1_EMPTY, json={"value": 9, "expected": 12})
    body = assert_stale(r, cell("m1", "2026-11-09", None, "pending"))
    assert body["error"]["message"] == stale_score_message("empty")
    assert stored_score("m1", "2026-11-09") is None


def test_API_52b_clearing_an_empty_cell_with_expected_null_is_200(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put(M1_EMPTY, json={"value": None, "expected": None})
    assert r.status_code == 200, r.text
    assert r.json() == cell("m1", "2026-11-09", None, "pending")
    assert stored_score("m1", "2026-11-09") is None


# ---------------------------------------------------------------------------
# API-52c: clearing (`value: null`) with `expected`
# ---------------------------------------------------------------------------
def test_API_52c_clear_with_matching_expected_deletes(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put(M1_SCORED, json={"value": None, "expected": 8})
    assert r.status_code == 200, r.text
    assert r.json() == cell("m1", "2026-11-02", None, "off_track")
    assert stored_score("m1", "2026-11-02") is None


def test_API_52c_clear_with_stale_expected_is_409_and_keeps_the_score(as_user: AsUser) -> None:
    blake, casey = as_user(TM_LEAD_2), as_user(TM_LEAD)
    assert casey.put(M1_SCORED, json={"value": 13}).status_code == 200
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)
    r = blake.put(M1_SCORED, json={"value": None, "expected": 8})
    assert_stale(r, cell("m1", "2026-11-02", 13, "on_track"))
    assert stored_score("m1", "2026-11-02") == "13.0000"
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before


def test_API_52c_clear_of_a_cell_someone_else_already_cleared_is_409(as_user: AsUser) -> None:
    blake, casey = as_user(TM_LEAD_2), as_user(TM_LEAD)
    assert casey.put(M1_SCORED, json={"value": None}).status_code == 200
    r = blake.put(M1_SCORED, json={"value": None, "expected": 8})
    assert_stale(r, cell("m1", "2026-11-02", None, "off_track"))


# ---------------------------------------------------------------------------
# API-52d: without `expected` the score is last write wins (SC-2 unchanged)
# ---------------------------------------------------------------------------
def test_API_52d_absent_expected_is_last_write_wins(as_user: AsUser) -> None:
    blake, casey = as_user(TM_LEAD_2), as_user(TM_LEAD)
    assert casey.put(M1_SCORED, json={"value": 12, "expected": 8}).status_code == 200
    r = blake.put(M1_SCORED, json={"value": 9})
    assert r.status_code == 200, r.text
    assert r.json() == cell("m1", "2026-11-02", 9, "off_track")
    r = blake.put(M1_SCORED, json={"value": None})
    assert r.status_code == 200, r.text
    assert stored_score("m1", "2026-11-02") is None


# ---------------------------------------------------------------------------
# API-52e: `expected` is validated like `value` (AUTH-5); check order is unchanged
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw",
    [
        pytest.param('{"value": 1, "expected": "8"}', id="string"),
        pytest.param('{"value": 1, "expected": true}', id="boolean"),
        pytest.param('{"value": 1, "expected": 8.00001}', id="five_decimals"),
        pytest.param('{"value": 1, "expected": 1e12}', id="out_of_range"),
        pytest.param('{"value": 1, "expected": NaN}', id="nan"),
        pytest.param('{"value": 1, "expected": [8]}', id="list"),
        pytest.param('{"expected": 8}', id="value_missing"),
        pytest.param('{"value": 1, "expected": 8, "expected_value": 8}', id="unknown_key"),
    ],
)
def test_API_52e_invalid_expected_is_422(as_user: AsUser, raw: str) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put(M1_SCORED, content=raw, headers={"Content-Type": "application/json"})
    assert_error(r, 422, "validation_error")
    assert stored_score("m1", "2026-11-02") == "8.0000"


def test_API_52e_expected_does_not_change_observer_403_or_cross_team_404(as_user: AsUser) -> None:
    observer, finley = as_user(OBS_LEAD), as_user(TM_SALES)
    assert_error(observer.put(M1_SCORED, json={"value": 9, "expected": 8}), 403, "forbidden")
    assert_error(observer.put(M1_SCORED, json={"value": 9, "expected": 7}), 403, "forbidden")
    assert_error(finley.put(M1_SCORED, json={"value": 9, "expected": 8}), 404, "not_found")
    assert_error(finley.put(M1_SCORED, json={"value": 9, "expected": "x"}), 404, "not_found")
    assert stored_score("m1", "2026-11-02") == "8.0000"


# ---------------------------------------------------------------------------
# API-53: Issue priority with `expected_priority`
# ---------------------------------------------------------------------------
def test_API_53_priority_matching_expected_saves(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    r = casey.patch("/api/teams/team_lead/issues/i3", json={"priority": 1, "expected_priority": 3})
    assert r.status_code == 200, r.text
    assert r.json()["priority"] == 1
    r = casey.patch("/api/teams/team_lead/issues/i4", json={"priority": 5, "expected_priority": None})
    assert r.status_code == 200, r.text
    assert r.json()["priority"] == 5
    r = casey.patch("/api/teams/team_lead/issues/i4", json={"priority": None, "expected_priority": 5})
    assert r.status_code == 200, r.text
    assert r.json()["priority"] is None
    r = casey.patch("/api/teams/team_lead/issues/i3", json={"priority": 1, "expected_priority": 1})
    assert r.status_code == 200, "same value, matching expected: a normal 200"


def test_API_53_priority_stale_expected_is_409_and_unchanged(as_user: AsUser) -> None:
    casey, blake = as_user(TM_LEAD), as_user(TM_LEAD_2)
    assert casey.patch("/api/teams/team_lead/issues/i3", json={"priority": 5}).status_code == 200
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)

    r = blake.patch("/api/teams/team_lead/issues/i3", json={"priority": 1, "expected_priority": 3})

    body = assert_error(r, 409, "conflict")
    current = body["error"]["details"]["current"]
    assert current == issue(blake, "i3"), "details.current is the Issue as it is now"
    assert current["priority"] == 5
    assert body["error"]["message"] == stale_priority_message("priority 5")
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before


def test_API_53_priority_expected_null_against_a_set_priority_is_409(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    r = casey.patch("/api/teams/team_lead/issues/i3", json={"priority": 1, "expected_priority": None})
    assert assert_error(r, 409, "conflict")["error"]["details"]["current"]["priority"] == 3
    r = casey.patch("/api/teams/team_lead/issues/i4", json={"priority": 1, "expected_priority": 2})
    body = assert_error(r, 409, "conflict")
    assert body["error"]["details"]["current"]["priority"] is None
    assert body["error"]["message"] == stale_priority_message("no priority")
    assert issue(casey, "i4")["priority"] is None


def test_API_53_absent_expected_priority_is_last_write_wins(as_user: AsUser) -> None:
    casey, blake = as_user(TM_LEAD), as_user(TM_LEAD_2)
    assert (
        casey.patch(
            "/api/teams/team_lead/issues/i3", json={"priority": 5, "expected_priority": 3}
        ).status_code
        == 200
    )
    r = blake.patch("/api/teams/team_lead/issues/i3", json={"priority": 2})
    assert r.status_code == 200, r.text
    assert r.json()["priority"] == 2


def test_API_53_solved_issue_keeps_its_own_409(as_user: AsUser) -> None:
    """INT-20 still applies, and is told apart from a stale priority by its message and `details: null`."""
    casey = as_user(TM_LEAD)
    plain = assert_error(casey.patch("/api/teams/team_lead/issues/i6", json={"priority": 5}), 409, "conflict")
    for expected in (2, 4, None):  # i6 is solved with priority 2: matching or not, the answer is the same
        r = casey.patch("/api/teams/team_lead/issues/i6", json={"priority": 5, "expected_priority": expected})
        body = assert_error(r, 409, "conflict")
        assert body == plain, expected
    assert plain["error"]["details"] is None
    assert plain["error"]["message"] == SOLVED_MESSAGE
    assert issue(casey, "i6")["priority"] == 2


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"priority": 1, "expected_priority": 0}, id="zero"),
        pytest.param({"priority": 1, "expected_priority": 6}, id="six"),
        pytest.param({"priority": 1, "expected_priority": "3"}, id="string"),
        pytest.param({"priority": 1, "expected_priority": 3.0}, id="float"),
        pytest.param({"priority": 1, "expected_priority": True}, id="boolean"),
        pytest.param({"expected_priority": 3}, id="priority_missing"),
        pytest.param({"priority": 1, "expected": 3}, id="unknown_key"),
    ],
)
def test_API_53_invalid_expected_priority_is_422(as_user: AsUser, body: dict[str, Any]) -> None:
    casey = as_user(TM_LEAD)
    assert_error(casey.patch("/api/teams/team_lead/issues/i3", json=body), 422, "validation_error")
    assert issue(casey, "i3")["priority"] == 3


def test_API_53_expected_priority_does_not_change_observer_403_or_cross_team_404(as_user: AsUser) -> None:
    observer, ops = as_user(OBS_LEAD), as_user(TM_OPS)
    body = {"priority": 1, "expected_priority": 3}
    assert_error(observer.patch("/api/teams/team_lead/issues/i3", json=body), 403, "forbidden")
    assert_error(ops.patch("/api/teams/team_lead/issues/i3", json=body), 404, "not_found")
    assert_error(ops.patch("/api/teams/team_ops/issues/i3", json=body), 404, "not_found")
    assert issue(as_user(TM_LEAD), "i3")["priority"] == 3


# ---------------------------------------------------------------------------
# API-54: a stale write broadcasts nothing; a successful one still does (after commit)
# ---------------------------------------------------------------------------
def test_API_54_stale_write_broadcasts_nothing(as_user: AsUser, sockets) -> None:
    lead_ws, _ = sockets.open(LEAD, as_user(TM_LEAD_3))
    ws_drain(lead_ws, quiet=0.2)
    blake = as_user(TM_LEAD_2)
    assert_error(blake.put(M1_SCORED, json={"value": 9, "expected": 7}), 409, "conflict")
    assert_error(
        blake.patch("/api/teams/team_lead/issues/i3", json={"priority": 1, "expected_priority": 4}),
        409,
        "conflict",
    )
    ws_assert_silent(lead_ws, is_team_event, SYNC_BUDGET_S, "broadcast for a stale write")

    assert blake.put(M1_SCORED, json={"value": 9, "expected": 8}).status_code == 200
    msg = ws_wait_for(lead_ws, lambda m: m.get("type") == "invalidate", SYNC_BUDGET_S, "invalidate")
    assert "scorecard" in msg["resources"]


def test_API_54_clearing_an_empty_cell_with_expected_null_broadcasts_nothing(
    as_user: AsUser, sockets
) -> None:
    """A compare-and-set that applies but changes nothing (the cell was empty and stays empty) writes no
    row, so there is nothing for other browsers to refetch."""
    lead_ws, _ = sockets.open(LEAD, as_user(TM_LEAD_3))
    ws_drain(lead_ws, quiet=0.2)
    blake = as_user(TM_LEAD_2)
    r = blake.put(M1_EMPTY, json={"value": None, "expected": None})
    assert r.status_code == 200, r.text
    ws_assert_silent(lead_ws, is_team_event, SYNC_BUDGET_S, "broadcast for a write that changed nothing")


# ---------------------------------------------------------------------------
# API-55: concurrent writers that saw the same value: exactly one wins, the rest 409, never 500
# ---------------------------------------------------------------------------
def _statuses(responses: list[httpx.Response]) -> list[int]:
    statuses = [r.status_code for r in responses]
    assert all(s in (200, 409) for s in statuses), [(r.status_code, r.text) for r in responses]
    return statuses


@pytest.mark.parametrize(
    ("path", "expected", "values"),
    [
        pytest.param(M1_SCORED, 8, [9, 10], id="two_writers_update"),
        pytest.param(M1_SCORED, 8, [100 + k for k in range(10)], id="ten_writers_update"),
        pytest.param(M1_EMPTY, None, [100 + k for k in range(10)], id="ten_writers_into_empty_cell"),
        pytest.param(M1_SCORED, 8, [None, 9, None, 10, None, 11], id="clears_and_updates"),
    ],
)
def test_API_55_concurrent_score_writers_with_the_same_expected_exactly_one_wins(
    as_user: AsUser, path: str, expected: int | None, values: list[int | None]
) -> None:
    users = [TM_LEAD, TM_LEAD_2, TM_LEAD_3]
    clients = [as_user(users[k % len(users)]) for k in range(len(values))]
    responses = run_concurrently(
        [
            lambda c=c, v=v: c.put(path, json={"value": v, "expected": expected})
            for c, v in zip(clients, values, strict=True)
        ]
    )
    statuses = _statuses(responses)
    assert statuses.count(200) == 1, f"exactly one writer may win: {statuses}"
    winner = statuses.index(200)
    won = responses[winner].json()
    week = path.rsplit("/", 1)[1]
    assert won["value"] == values[winner]
    for k, r in enumerate(responses):
        if k != winner:
            assert r.json()["error"]["details"] == {"current": won}, "the losers see the winner's value"
    assert score_cell(clients[0], "m1", week) == won


def test_API_55_concurrent_priority_writers_with_the_same_expected_exactly_one_wins(as_user: AsUser) -> None:
    users = [TM_LEAD, TM_LEAD_2, TM_LEAD_3]
    priorities = [1, 2, 4, 5, None, 1, 2, 4, 5, None]
    clients = [as_user(users[k % len(users)]) for k in range(len(priorities))]
    path = "/api/teams/team_lead/issues/i3"
    responses = run_concurrently(
        [
            lambda c=c, p=p: c.patch(path, json={"priority": p, "expected_priority": 3})
            for c, p in zip(clients, priorities, strict=True)
        ]
    )
    statuses = _statuses(responses)
    assert statuses.count(200) == 1, f"exactly one writer may win: {statuses}"
    winner = statuses.index(200)
    assert responses[winner].json()["priority"] == priorities[winner]
    for k, r in enumerate(responses):
        if k != winner:
            assert r.json()["error"]["details"]["current"]["priority"] == priorities[winner]
    assert issue(clients[0], "i3")["priority"] == priorities[winner]


def test_API_55_concurrent_solve_and_priority_change_never_500(as_user: AsUser) -> None:
    """A priority change racing a solve: either the change lands first (then the solve), or the solve wins
    and the change gets INT-20's 409. Both orders leave a consistent row."""
    casey, blake = as_user(TM_LEAD), as_user(TM_LEAD_2)
    responses = run_concurrently(
        [
            lambda: casey.post("/api/teams/team_lead/issues/i3/solve", json={"note": "Done"}),
            lambda: blake.patch(
                "/api/teams/team_lead/issues/i3", json={"priority": 1, "expected_priority": 3}
            ),
        ]
    )
    solve, change = responses
    assert solve.status_code == 200, solve.text
    final = issue(casey, "i3")
    if change.status_code == 200:
        assert final["priority"] == 1
    else:
        body = assert_error(change, 409, "conflict")
        assert body["error"]["details"] is None and body["error"]["message"] == SOLVED_MESSAGE
        assert final["priority"] == 3
