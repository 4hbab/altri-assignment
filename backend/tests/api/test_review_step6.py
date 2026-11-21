"""Regression tests for the step-6 review findings (commit 0c2de07 and earlier).

API-46   a seeded meeting's summary at a date when its reviewed week has left the 13-week window still
         equals the independent oracle (the scores of the reviewed week are loaded, not only the window's).
API-47c  INT-1 with stored links: back-to-back meetings in the same second do not share records; the next
         meeting starts empty and the earlier summary does not change.
API-47d  `end` racing a solve / Add To-Do: the end response is the summary (GET /summary afterwards).
API-15   advance and end refuse an Observer even if one were the facilitator (defence in depth).
API-11   huge exponents are a 422 on `value` (never a 500); trailing zeros past 4 places are accepted.
API-11   a decimal rating (8.0) is a 422 on `rating`.
API-26b  signing in again on the same cookie jar closes the old session's socket with 4401.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx
import psycopg
import pytest
from websockets.exceptions import ConnectionClosed

from .helpers import (
    DATABASE_URL,
    LEAD,
    OBS_LEAD,
    TM_LEAD,
    TM_LEAD_2,
    TM_LEAD_3,
    assert_error,
    end,
    get_ok,
    join,
    meeting_state,
    mt_path,
    oracle_report,
    raw_request,
    reset_stack,
    run_concurrently,
    set_clock,
    start_meeting,
    team_snapshot,
    to_conclude,
    ws_drain,
    ws_recv_json,
)

pytestmark = pytest.mark.api

AsUser = Callable[[str], httpx.Client]
SCORE_PATH = "/api/teams/team_lead/measurables/m1/scores/2026-11-09"
REPORT_KEYS = (
    "scorecard_week",
    "measurable_status",
    "issues_solved",
    "todos_created",
    "attendee_ids",
    "rating",
)


def _stored_score(measurable_id: str, week: str) -> str | None:
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            "SELECT value::text FROM scores WHERE measurable_id = %s AND week_start = %s",
            (measurable_id, week),
        ).fetchone()
    return None if row is None else str(row[0])


# ---------------------------------------------------------------------------
# Finding 1: a seeded meeting's reviewed week outside the 13-week window
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("now", ["2027-01-20T15:00:00Z", "2027-02-01T15:00:00Z"])
def test_API_46_seeded_summaries_match_the_oracle_after_their_week_left_the_window(
    as_user: AsUser, now: str
) -> None:
    reset_stack(now)
    casey = as_user(TM_LEAD)  # signs in after the reset
    expected = oracle_report(now)["teams"][LEAD]["meetings"]
    assert expected["mt1"]["measurable_status"] == {
        "m1": "on_track",
        "m2": "on_track",
        "m3": "on_track",
        "m4": "on_track",
        "m5": "off_track",
    }, "the oracle's mt1 statuses (Oct 19) do not depend on the date"
    for mt in ("mt1", "mt2"):
        summary = get_ok(casey, mt_path(LEAD, mt, "/summary"))
        assert {k: summary[k] for k in REPORT_KEYS} == expected[mt], mt


# ---------------------------------------------------------------------------
# Finding 2: INT-1 counts stored links for meetings the app ran
# ---------------------------------------------------------------------------
def test_API_47c_back_to_back_meetings_in_the_same_second_share_nothing(as_user: AsUser) -> None:
    casey, dana = as_user(TM_LEAD), as_user(TM_LEAD_3)
    first = start_meeting(casey)["id"]
    r = casey.post("/api/teams/team_lead/issues/i3/solve", json={"note": "Solved in the first meeting"})
    assert r.status_code == 200, r.text
    r = casey.post(
        "/api/teams/team_lead/issues/i3/todos", json={"title": "First follow-up", "owner_id": TM_LEAD}
    )
    assert r.status_code == 201, r.text
    first_todo = r.json()["id"]
    first_summary = end(casey, first)
    assert first_summary["issues_solved"] == ["i3"] and first_summary["todos_created"] == [first_todo]

    # No clock advance: pin the clock back to the first meeting's end, so the next meeting starts (and
    # its records are written) in the very second the first one ended.
    set_clock(first_summary["ended_at"])
    second = start_meeting(dana)
    assert second["started_at"] == first_summary["ended_at"], "the test needs the same second"
    assert second["issues_solved"] == [] and second["todos_created"] == [], "the next meeting starts empty"
    r = dana.post("/api/teams/team_lead/issues/i1/solve", json={"note": "Solved in the second meeting"})
    assert r.status_code == 200, r.text
    assert r.json()["solved_at"] == first_summary["ended_at"], "the test needs the same second"
    r = dana.post(
        "/api/teams/team_lead/issues/i1/todos", json={"title": "Second follow-up", "owner_id": TM_LEAD}
    )
    assert r.status_code == 201, r.text
    second_todo = r.json()["id"]

    state = meeting_state(dana, second["id"])
    assert [i["id"] for i in state["issues_solved"]] == ["i1"]
    assert [t["id"] for t in state["todos_created"]] == [second_todo]
    assert get_ok(casey, mt_path(LEAD, first, "/summary")) == first_summary, (
        "the earlier summary is unchanged"
    )
    ended = end(dana, second["id"])
    assert ended["issues_solved"] == ["i1"] and ended["todos_created"] == [second_todo]
    assert get_ok(casey, mt_path(LEAD, first, "/summary")) == first_summary
    first_state = meeting_state(casey, first)
    assert [i["id"] for i in first_state["issues_solved"]] == ["i3"]
    assert [t["id"] for t in first_state["todos_created"]] == [first_todo]


@pytest.mark.parametrize("issue_id", ["i1", "i2", "i3", "i4", "i5"])
def test_API_47d_end_racing_a_solve_returns_the_summary_that_get_returns(
    as_user: AsUser, issue_id: str
) -> None:
    casey, dana = as_user(TM_LEAD), as_user(TM_LEAD_3)
    meeting_id = start_meeting(casey)["id"]
    join(dana, meeting_id)
    responses = run_concurrently(
        [
            lambda: casey.post(mt_path(LEAD, meeting_id, "/end")),
            lambda: dana.post(
                f"/api/teams/team_lead/issues/{issue_id}/solve", json={"note": "Racing the end"}
            ),
            lambda: dana.post(
                f"/api/teams/team_lead/issues/{issue_id}/todos", json={"title": "Racing", "owner_id": TM_LEAD}
            ),
        ]
    )
    ended, solved, todo = responses
    assert ended.status_code == 200, ended.text
    assert solved.status_code == 200, solved.text
    assert todo.status_code == 201, todo.text
    assert get_ok(casey, mt_path(LEAD, meeting_id, "/summary")) == ended.json()
    assert get_ok(dana, mt_path(LEAD, meeting_id, "/summary"))["issues_solved"] in ([], [issue_id])


# ---------------------------------------------------------------------------
# Finding 6: advance and end check the role too
# ---------------------------------------------------------------------------
def test_API_15_observer_facilitator_cannot_advance_or_end(as_user: AsUser) -> None:
    casey, olive = as_user(TM_LEAD), as_user(OBS_LEAD)
    meeting_id = start_meeting(casey)["id"]
    join(olive, meeting_id)
    with psycopg.connect(DATABASE_URL) as conn:  # a state the API never creates: an Observer facilitating
        conn.execute("UPDATE meetings SET facilitator_id = %s WHERE id = %s", (OBS_LEAD, meeting_id))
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
# Finding 5: exponent overflow and trailing zeros
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "written",
    [
        "1e1000000",
        "-1E+999999999999999999",
        "1E+9999999999999999999999",
        "-1e-1000000",
        "1e12",
        "1.000000000000000000000000000000000001",
    ],
    ids=["huge_exponent", "max_emax", "beyond_decimal_range", "tiny", "exactly_1e12", "37_digits"],
)
def test_API_11_score_with_extreme_exponent_is_422_on_value(as_user: AsUser, written: str) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD)
    body = assert_error(
        raw_request(blake, "PUT", SCORE_PATH, f'{{"value": {written}}}'), 422, "validation_error"
    )
    assert [d["field"] for d in body["error"]["details"]] == ["value"], body
    assert team_snapshot(blake, LEAD) == before
    assert _stored_score("m1", "2026-11-09") is None


@pytest.mark.parametrize(
    ("written", "stored", "echoed"),
    [
        pytest.param("1.50000", "1.5000", 1.5, id="five_places_trailing_zero"),
        pytest.param("2.000000000", "2.0000", 2.0, id="nine_zeros"),
        pytest.param("12.34560", "12.3456", 12.3456, id="four_significant_places"),
        pytest.param("0E+1000000", "0.0000", 0, id="zero_with_huge_exponent"),
        pytest.param("0.00000", "0.0000", 0, id="zero_five_places"),
        pytest.param("1.5E+2", "150.0000", 150, id="positive_exponent"),
    ],
)
def test_API_11_trailing_zeros_beyond_4_places_are_accepted(
    as_user: AsUser, written: str, stored: str, echoed: float
) -> None:
    blake = as_user(TM_LEAD_2)
    r = raw_request(blake, "PUT", SCORE_PATH, f'{{"value": {written}}}')
    assert r.status_code == 200, r.text
    assert r.json()["value"] == echoed, r.json()
    assert _stored_score("m1", "2026-11-09") == stored


# ---------------------------------------------------------------------------
# Finding 7: rating must be an integer
# ---------------------------------------------------------------------------
def test_API_11_decimal_rating_in_conclude_is_422_on_rating(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    meeting_id = start_meeting(casey)["id"]
    to_conclude(casey, meeting_id)
    body = assert_error(
        raw_request(casey, "PUT", mt_path(LEAD, meeting_id, "/rating"), '{"rating": 8.0}'),
        422,
        "validation_error",
    )
    assert [d["field"] for d in body["error"]["details"]] == ["rating"], body
    assert meeting_state(casey, meeting_id)["ratings"] == []
    r = raw_request(casey, "PUT", mt_path(LEAD, meeting_id, "/rating"), '{"rating": 8}')  # positive control
    assert r.status_code == 200 and r.json()["ratings"] == [{"user_id": TM_LEAD, "rating": 8}], r.text


# ---------------------------------------------------------------------------
# Finding 4: re-sign-in revokes the previous session and closes its socket
# ---------------------------------------------------------------------------
def _close_code(ws, timeout: float = 3.0) -> int | None:  # type: ignore[no-untyped-def]
    try:
        while True:
            ws_recv_json(ws, timeout=timeout)
    except ConnectionClosed as exc:
        return exc.rcvd.code if exc.rcvd is not None else None
    except TimeoutError:
        pytest.fail("the socket stayed open")


def test_API_26b_signing_in_again_closes_the_old_sessions_socket(as_user: AsUser, sockets) -> None:  # type: ignore[no-untyped-def]
    casey = as_user(TM_LEAD)
    old_ws, _ = sockets.open(LEAD, casey)
    ws_drain(old_ws, quiet=0.2)
    old_cookie = casey.cookies["l10_session"]
    r = casey.post("/api/session", json={"user_id": TM_LEAD_2})  # same jar: the old cookie is sent
    assert r.status_code == 200, r.text
    assert casey.cookies["l10_session"] != old_cookie
    assert _close_code(old_ws) == 4401
    new_ws, hello = sockets.open(LEAD, casey)  # the new session's socket works
    assert hello["type"] == "hello"
    started = start_meeting(casey)  # now as u2 (Blake), a Leadership Team Member
    assert started["facilitator"]["id"] == TM_LEAD_2
    msgs = ws_drain(new_ws, quiet=0.5)
    assert any(m["type"] == "meeting" and m["meeting"]["id"] == started["id"] for m in msgs), msgs
