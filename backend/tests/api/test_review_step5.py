"""Regression tests for the step-5 review findings (commit dca44bf).

API-30  scores keep their exact decimal value end to end: parsed from the JSON text as a decimal (never a
        float), stored exactly, and written back as the exact JSON number (contracts.md section 1).
API-11  more than 4 decimal places is refused even when a float would round it away; titles and notes
        need a visible character and refuse control characters (normal Unicode is fine).
API-04  Make it an Issue returns the cell's unsolved linked Issue (200) whatever the cell's status is now
        (brief 2.5/2.6); the off-track and week rules apply only to creating a new Issue (API-06).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

import httpx
import psycopg
import pytest

from .helpers import (
    DATABASE_URL,
    LEAD,
    TM_LEAD,
    TM_LEAD_2,
    assert_error,
    expected_issue,
    get_ok,
    raw_request,
    team_snapshot,
)

pytestmark = pytest.mark.api

AsUser = Callable[[str], httpx.Client]
SCORE_PATH = "/api/teams/team_lead/measurables/m1/scores/2026-11-09"


def _stored_score(measurable_id: str, week: str) -> str | None:
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            "SELECT value::text FROM scores WHERE measurable_id = %s AND week_start = %s",
            (measurable_id, week),
        ).fetchone()
    return None if row is None else str(row[0])


def _raw_value(text: str) -> str:
    """The `value` number exactly as written in a Cell response body."""
    match = re.search(r'"value"\s*:\s*(-?[0-9][0-9.eE+-]*)', text)
    assert match, text
    return match.group(1)


# ---------------------------------------------------------------------------
# Finding 1: exact score precision
# ---------------------------------------------------------------------------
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
    blake = as_user(TM_LEAD_2)
    r = raw_request(blake, "PUT", SCORE_PATH, f'{{"value": {written}}}')
    assert r.status_code == 200, r.text
    assert _raw_value(r.text) == echoed, r.text
    assert _stored_score("m1", "2026-11-09") == stored
    sc = blake.get("/api/teams/team_lead/scorecard")
    assert sc.status_code == 200
    compact = sc.text.replace(" ", "")
    assert f'"measurable_id":"m1","week_start":"2026-11-09","value":{echoed},' in compact, sc.text


@pytest.mark.parametrize(
    "written",
    ["1.00000000000000001", "999999999999.00031", "1.23456", "0.00001"],
    ids=["float_rounds_away_17dp", "max_magnitude_5dp", "five_dp", "below_smallest_step"],
)
def test_API_11_score_with_more_than_4_decimals_is_422_even_if_a_float_hides_it(
    as_user: AsUser, written: str
) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD)
    r = raw_request(blake, "PUT", SCORE_PATH, f'{{"value": {written}}}')
    body = assert_error(r, 422, "validation_error")
    assert [d["field"] for d in body["error"]["details"]] == ["value"], body
    assert team_snapshot(blake, LEAD) == before
    assert _stored_score("m1", "2026-11-09") is None


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_API_11_non_finite_score_is_422_on_the_value_field(as_user: AsUser, constant: str) -> None:
    blake = as_user(TM_LEAD_2)
    body = assert_error(
        raw_request(blake, "PUT", SCORE_PATH, f'{{"value": {constant}}}'), 422, "validation_error"
    )
    assert [d["field"] for d in body["error"]["details"]] == ["value"], body
    assert _stored_score("m1", "2026-11-09") is None


def test_API_11_rating_and_priority_still_refuse_decimal_numbers(as_user: AsUser) -> None:
    """Bodies are now parsed with decimals; integer fields must still refuse 2.0 and 7.5."""
    blake = as_user(TM_LEAD_2)
    for raw in ('{"priority": 2.0}', '{"priority": 2.5}'):
        assert_error(
            raw_request(blake, "PATCH", "/api/teams/team_lead/issues/i1", raw), 422, "validation_error"
        )
    assert get_ok(blake, "/api/teams/team_lead/issues")[1]["id"] == "i1"


# ---------------------------------------------------------------------------
# Finding 2: Make it an Issue returns the existing unsolved linked Issue whatever the cell's status
# ---------------------------------------------------------------------------
def test_API_04_existing_issue_is_returned_even_after_the_cell_went_on_track(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    r = blake.put("/api/teams/team_lead/measurables/m1/scores/2026-11-02", json={"value": 12})
    assert r.status_code == 200 and r.json()["status"] == "on_track", r.text
    r = blake.post("/api/teams/team_lead/measurables/m1/scores/2026-11-02/issue")
    assert r.status_code == 200, r.text
    assert r.json() == expected_issue("i5")
    # nothing was created
    assert [i["id"] for i in get_ok(blake, "/api/teams/team_lead/issues")] == ["i2", "i1", "i5", "i3", "i4"]


def test_API_06_on_track_cell_without_linked_issue_is_still_422(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD)
    assert_error(
        blake.post("/api/teams/team_lead/measurables/m2/scores/2026-11-02/issue"), 422, "validation_error"
    )
    assert team_snapshot(blake, LEAD) == before


def test_API_25_make_issue_documents_its_409(anon: httpx.Client) -> None:
    doc = anon.get("/openapi.json").json()
    op = doc["paths"]["/api/teams/{team_id}/measurables/{measurable_id}/scores/{week}/issue"]["post"]
    assert "409" in op["responses"], sorted(op["responses"])


# ---------------------------------------------------------------------------
# Finding 3: titles and notes need a visible character; control characters are refused
# ---------------------------------------------------------------------------
INVISIBLE_OR_CONTROL = [
    pytest.param("​", id="zero_width_space_only"),
    pytest.param("‮", id="right_to_left_override_only"),
    pytest.param("​‌‍﻿", id="format_chars_only"),
    pytest.param("　 ", id="unicode_spaces_only"),
    pytest.param("ok\u0007bell", id="c0_control_inside"),
    pytest.param("ok\u009bcsi", id="c1_control_inside"),
    pytest.param("ok\u007fdel", id="delete_inside"),
    pytest.param("line\nbreak", id="newline_in_title"),
]


@pytest.mark.parametrize("title", INVISIBLE_OR_CONTROL)
def test_API_11_invisible_or_control_issue_title_is_422(as_user: AsUser, title: str) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD)
    body = assert_error(
        blake.post("/api/teams/team_lead/issues", json={"title": title}), 422, "validation_error"
    )
    assert [d["field"] for d in body["error"]["details"]] == ["title"], body
    assert team_snapshot(blake, LEAD) == before


@pytest.mark.parametrize("note", ["​", "‮​", "fixed\u0000", "a\u001bb"])
def test_API_11_invisible_or_control_resolution_note_is_422(as_user: AsUser, note: str) -> None:
    blake = as_user(TM_LEAD_2)
    body = assert_error(
        raw_request(blake, "POST", "/api/teams/team_lead/issues/i1/solve", json.dumps({"note": note})),
        422,
        "validation_error",
    )
    assert [d["field"] for d in body["error"]["details"]] == ["note"], body
    assert "i1" in [i["id"] for i in get_ok(blake, "/api/teams/team_lead/issues")]


@pytest.mark.parametrize(
    "title",
    ["Café crème déjà vu", "Ship it 🚀", "顧客の解約", "عميل", "a​b (zero width inside visible text)"],
)
def test_API_11_positive_control_normal_unicode_titles_are_accepted(as_user: AsUser, title: str) -> None:
    r = as_user(TM_LEAD).post("/api/teams/team_lead/issues", json={"title": title})
    assert r.status_code == 201, r.text
    assert r.json()["title"] == title


def test_API_11_positive_control_multiline_resolution_note_is_accepted(as_user: AsUser) -> None:
    note = "Root cause found.\nFollow-up owner assigned.\tDone."
    r = as_user(TM_LEAD).post("/api/teams/team_lead/issues/i1/solve", json={"note": note})
    assert r.status_code == 200, r.text
    assert r.json()["resolution_note"] == note
