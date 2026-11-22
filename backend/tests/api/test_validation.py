"""Input validation at the API: API-11..14 (AUTH-5, IS-3..IS-6, SC-2, INT-6, INT-9, INT-14, PLAT-1).

API-11   invalid input is 422 and writes nothing; scores keep exact decimals, refuse non-finite values,
         more than 4 places and |v| >= 10^12 (contracts.md section 1); integer fields refuse decimals; titles
         and notes need a visible character and refuse control characters.
AUTH-5   a NUL byte in a path id is the same 404 as an unknown id; in a body string it is 422 (never 500).
API-11b  no mass assignment.  API-11c  JSON-only writes (415).  API-11d  origin rule (403) before 415 / 401.
PLAT-1   the proxy refuses a body over the API's limit with the JSON error envelope, not an HTML page.
API-12..14  To-Do owners, Add To-Do from an Issue, score weeks.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pytest

from .helpers import (
    ADMIN,
    FOREIGN_ORIGIN,
    LEAD,
    LEAD_MEETING_PATHS,
    MISSING_TEAM,
    OVERSIZED,
    SALES,
    SCORE_PATH,
    TM_LEAD,
    TM_LEAD_2,
    TM_LEAD_3,
    TM_SALES,
    WEB_ORIGIN,
    WRITE_ENDPOINTS,
    AsUser,
    advance,
    assert_between,
    assert_error,
    error_code,
    expected_issue,
    get_ok,
    is_number,
    join,
    meeting_state,
    mt_path,
    raw_request,
    reset_stack,
    score_cell,
    server_now,
    start_meeting,
    stored_score,
    strip_volatile,
    team_snapshot,
    to_conclude,
    user_ref,
)

pytestmark = pytest.mark.api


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
    body = assert_error(r, 422, "validation_error")
    assert [d["field"] for d in body["error"]["details"]] == ["body"], "a non-JSON body is the body's fault"
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before


@pytest.mark.parametrize(
    "raw",
    [b"{not json", b'{"user_id": "u2"', b"", b"[]", b'"u2"'],
    ids=["garbage", "truncated", "empty", "array", "string"],
)
def test_API_11_malformed_sign_in_body_names_the_body_field(anon: httpx.Client, raw: bytes) -> None:
    """A body that is not a JSON object is reported on the field "body" (not a byte offset), and signs
    nobody in."""
    r = anon.post("/api/session", content=raw, headers={"Content-Type": "application/json"})
    body = assert_error(r, 422, "validation_error")
    assert [d["field"] for d in body["error"]["details"]] == ["body"], body
    assert "l10_session" not in anon.cookies
    assert_error(anon.get("/api/me"), 401, "unauthenticated")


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
# API-11 (titles and notes): a visible character is required; control characters are refused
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


# ---------------------------------------------------------------------------
# API-11 (strict bodies): scores must be finite JSON numbers, |v| < 10^12, at most 4 decimals; no
# coercion; To-Do titles 1..200 trimmed characters. The bodies are sent byte for byte, because Python's
# JSON encoder (and the server's) would otherwise accept or rewrite NaN / Infinity. contracts.md section 1.
# ---------------------------------------------------------------------------
# A refused score is 422 on the field "value", stores no row and leaves the team page unchanged; the
# snapshot re-reads the scorecard, so nothing unserializable (NaN, inf) reached the store.
REFUSED_SCORE_BODIES: list[Any] = [
    # not finite
    pytest.param('{"value": NaN}', id="score_nan"),
    pytest.param('{"value": Infinity}', id="score_infinity"),
    pytest.param('{"value": -Infinity}', id="score_minus_infinity"),
    # |v| >= 10^12
    pytest.param('{"value": 1e13}', id="score_1e13"),
    pytest.param('{"value": 1e12}', id="score_exactly_1e12"),
    pytest.param('{"value": -1000000000000}', id="score_minus_1e12"),
    # exponents beyond any range: 422, never a 500
    pytest.param('{"value": 1e1000000}', id="huge_exponent"),
    pytest.param('{"value": -1E+999999999999999999}', id="max_emax"),
    pytest.param('{"value": 1E+9999999999999999999999}', id="beyond_decimal_range"),
    pytest.param('{"value": -1e-1000000}', id="tiny"),
    # more than 4 decimal places, even where a float would round them away
    pytest.param('{"value": 1.23456}', id="score_5_decimal_places"),
    pytest.param('{"value": 1.00000000000000001}', id="float_rounds_away_17dp"),
    pytest.param('{"value": 999999999999.00031}', id="max_magnitude_5dp"),
    pytest.param('{"value": 0.00001}', id="below_smallest_step"),
    pytest.param('{"value": 1.000000000000000000000000000000000001}', id="37_digits"),
    # JSON numbers only: no strings, booleans or containers
    pytest.param('{"value": "12"}', id="score_numeric_string"),
    pytest.param('{"value": " 12 "}', id="padded_numeric_string"),
    pytest.param('{"value": "1e3"}', id="exponent_string"),
    pytest.param('{"value": "12.5"}', id="decimal_string"),
    pytest.param('{"value": "NaN"}', id="nan_string"),
    pytest.param('{"value": true}', id="score_true"),
    pytest.param('{"value": false}', id="score_false"),
    pytest.param('{"value": [12]}', id="list"),
    pytest.param('{"value": {"v": 1}}', id="object"),
    pytest.param("{}", id="score_missing_value"),
]


@pytest.mark.parametrize("body", REFUSED_SCORE_BODIES)
def test_API_11_refused_score_value_is_422_on_value_and_nothing_is_written(
    as_user: AsUser, body: str
) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)
    err = assert_error(raw_request(blake, "PUT", SCORE_PATH, body), 422, "validation_error")
    assert [d["field"] for d in err["error"]["details"]] == ["value"], err
    assert stored_score("m1", "2026-11-09") is None
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before


TODO_FROM_I3 = "/api/teams/team_lead/issues/i3/todos"
RAW_INVALID_WRITES: list[Any] = [
    pytest.param(
        "POST", TODO_FROM_I3, json.dumps({"title": "x" * 201, "owner_id": "u4"}), id="todo_title_201_chars"
    ),
    pytest.param(
        "POST", TODO_FROM_I3, json.dumps({"title": " \t\n  ", "owner_id": "u4"}), id="todo_whitespace_title"
    ),
    pytest.param("POST", TODO_FROM_I3, json.dumps({"title": 12, "owner_id": "u4"}), id="todo_title_number"),
    pytest.param("PATCH", "/api/teams/team_lead/todos/t31", '{"done": "true"}', id="todo_done_string"),
    pytest.param("PATCH", "/api/teams/team_lead/todos/t31", '{"done": 1}', id="todo_done_int"),
    pytest.param(
        "POST", "/api/teams/team_lead/issues", '{"title": "Valid", "priority": "3"}', id="priority_string"
    ),
    pytest.param(
        "POST", "/api/teams/team_lead/issues", '{"title": "Valid", "priority": true}', id="priority_true"
    ),
]


@pytest.mark.parametrize(("method", "path", "body"), RAW_INVALID_WRITES)
def test_API_11_strict_values_are_422_and_nothing_is_written(
    as_user: AsUser, method: str, path: str, body: str
) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)
    assert_error(raw_request(blake, method, path, body), 422, "validation_error")
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before


def test_API_11_priority_refuses_decimal_numbers(as_user: AsUser) -> None:
    """Bodies are parsed with decimals; the integer field `priority` must still refuse 2.0 and 2.5."""
    blake = as_user(TM_LEAD_2)
    for raw in ('{"priority": 2.0}', '{"priority": 2.5}'):
        body = assert_error(
            raw_request(blake, "PATCH", "/api/teams/team_lead/issues/i1", raw), 422, "validation_error"
        )
        assert [d["field"] for d in body["error"]["details"]] == ["priority"], body
    assert get_ok(blake, "/api/teams/team_lead/issues")[1]["id"] == "i1"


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


@pytest.mark.parametrize(
    ("body", "value"),
    [
        pytest.param('{"value": 1.2345}', 1.2345, id="4_decimal_places"),
        pytest.param('{"value": 999999999999}', 999999999999, id="just_under_1e12"),
        pytest.param('{"value": -999999999999}', -999999999999, id="just_over_minus_1e12"),
        pytest.param('{"value": 12.0}', 12, id="float_with_zero_fraction"),
    ],
)
def test_API_11_score_bounds_positive_control(as_user: AsUser, body: str, value: float) -> None:
    """The 422s above are about the bounds, not about decimals or large numbers as such."""
    blake = as_user(TM_LEAD_2)
    r = raw_request(blake, "PUT", SCORE_PATH, body)
    assert r.status_code == 200, r.text
    assert r.json()["value"] == value and is_number(r.json()["value"]), r.json()
    cell = score_cell(blake, "m1", "2026-11-09")
    assert cell["value"] == value, cell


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
    assert stored_score("m1", "2026-11-09") == stored


# ---------------------------------------------------------------------------
# AUTH-5: NUL bytes
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "nul_path", "unknown_path", "body"),
    [
        pytest.param("GET", "/api/teams/team%00lead", f"/api/teams/{MISSING_TEAM}", None, id="team"),
        pytest.param(
            "GET",
            "/api/teams/team_lead%00/scorecard",
            f"/api/teams/{MISSING_TEAM}/scorecard",
            None,
            id="team_sub_route",
        ),
        pytest.param(
            "PATCH",
            "/api/teams/team_lead/issues/i%001",
            "/api/teams/team_lead/issues/i_nope",
            {"priority": 1},
            id="issue",
        ),
        pytest.param(
            "PATCH",
            "/api/teams/team_lead/todos/t%0012",
            "/api/teams/team_lead/todos/t_nope",
            {"done": True},
            id="todo",
        ),
        pytest.param(
            "PUT",
            "/api/teams/team_lead/measurables/m1%00/scores/2026-11-09",
            "/api/teams/team_lead/measurables/m_nope/scores/2026-11-09",
            {"value": 1},
            id="measurable",
        ),
    ],
)
def test_AUTH_5_nul_in_path_id_is_404(
    as_user: AsUser, method: str, nul_path: str, unknown_path: str, body: dict | None
) -> None:
    casey = as_user(TM_LEAD)
    before = team_snapshot(casey, LEAD)
    kwargs = {} if body is None else {"json": body}
    r_nul = casey.request(method, nul_path, **kwargs)
    r_unknown = casey.request(method, unknown_path, **kwargs)
    assert_error(r_nul, 404, "not_found")
    assert r_nul.json() == r_unknown.json(), "a NUL id is just an id that does not exist"
    assert team_snapshot(casey, LEAD) == before


@pytest.mark.parametrize(
    ("method", "path", "body", "field"),
    [
        pytest.param("POST", "/api/teams/team_lead/issues", {"title": "a\u0000b"}, "title", id="issue_title"),
        pytest.param(
            "POST", "/api/teams/team_lead/issues/i1/solve", {"note": "done\u0000"}, "note", id="solve_note"
        ),
        pytest.param(
            "POST",
            "/api/teams/team_lead/issues/i3/todos",
            {"title": "\u0000", "owner_id": TM_LEAD},
            "title",
            id="todo_title",
        ),
        pytest.param(
            "POST",
            "/api/teams/team_lead/issues/i3/todos",
            {"title": "Fine", "owner_id": "u3\u0000"},
            "owner_id",
            id="todo_owner",
        ),
    ],
)
def test_AUTH_5_nul_in_body_string_is_422(
    as_user: AsUser, method: str, path: str, body: dict, field: str
) -> None:
    casey = as_user(TM_LEAD)
    before = team_snapshot(casey, LEAD)
    err = assert_error(casey.request(method, path, json=body), 422, "validation_error")
    assert [d["field"] for d in err["error"]["details"]] == [field]
    assert team_snapshot(casey, LEAD) == before


def test_AUTH_5_nul_in_sign_in_user_id_is_422(anon: httpx.Client) -> None:
    r = anon.post("/api/session", json={"user_id": "u\u0000"})
    assert_error(r, 422, "validation_error")
    assert "l10_session" not in anon.cookies


# ---------------------------------------------------------------------------
# API-11b: no mass assignment. Fields the server owns can never be set by a client (contracts.md 1).
# ---------------------------------------------------------------------------
NOV_1 = "2026-11-01T12:00:00Z"
MASS_ASSIGNMENT: list[Any] = [
    pytest.param(
        "POST", "/api/teams/team_lead/issues", {"title": "Mine", "owner_id": ADMIN}, id="issue_owner_id"
    ),
    pytest.param(
        "POST", "/api/teams/team_lead/issues", {"title": "Old", "created_at": NOV_1}, id="issue_created_at"
    ),
    pytest.param(
        "POST", "/api/teams/team_lead/issues", {"title": "Elsewhere", "team_id": SALES}, id="issue_team_id"
    ),
    pytest.param("POST", "/api/teams/team_lead/issues", {"title": "Chosen id", "id": "i99"}, id="issue_id"),
    pytest.param(
        "POST",
        "/api/teams/team_lead/issues",
        {"title": "Pre-solved", "solved_at": NOV_1, "resolution_note": "x"},
        id="issue_solved_at",
    ),
    pytest.param(
        "POST",
        TODO_FROM_I3,
        {"title": "Later", "owner_id": "u4", "due_date": "2026-12-31"},
        id="todo_due_date",
    ),
    pytest.param(
        "POST", TODO_FROM_I3, {"title": "Done", "owner_id": "u4", "done_at": NOV_1}, id="todo_done_at"
    ),
    pytest.param(
        "PATCH", "/api/teams/team_lead/todos/t31", {"done": True, "done_at": NOV_1}, id="patch_todo_done_at"
    ),
    pytest.param(
        "PATCH",
        "/api/teams/team_lead/todos/t31",
        {"done": True, "owner_id": ADMIN},
        id="patch_todo_owner_id",
    ),
    pytest.param(
        "PATCH",
        "/api/teams/team_lead/issues/i4",
        {"priority": 2, "title": "Renamed"},
        id="patch_issue_title",
    ),
    pytest.param(
        "POST",
        "/api/teams/team_lead/issues/i1/solve",
        {"note": "Backdated", "solved_at": NOV_1},
        id="solve_solved_at",
    ),
    pytest.param("PUT", SCORE_PATH, {"value": 12, "measurable_id": "m2"}, id="score_measurable_id"),
    pytest.param("PUT", SCORE_PATH, {"value": 12, "week_start": "2026-11-02"}, id="score_week_start"),
]


@pytest.mark.parametrize(("method", "path", "body"), MASS_ASSIGNMENT)
def test_API_11b_server_owned_fields_are_422_and_nothing_is_written(
    as_user: AsUser, method: str, path: str, body: dict
) -> None:
    blake = as_user(TM_LEAD_2)
    before = team_snapshot(blake, LEAD, LEAD_MEETING_PATHS)
    assert_error(blake.request(method, path, json=body), 422, "validation_error")
    assert team_snapshot(blake, LEAD, LEAD_MEETING_PATHS) == before
    assert team_snapshot(as_user(TM_SALES), SALES)["/api/teams/team_sales/issues?status=unsolved"] == [
        expected_issue("i8")
    ]


@pytest.mark.parametrize(
    "extra",
    [{"user_id": TM_LEAD_2}, {"user_id": TM_LEAD}, {"meeting_id": "mt1"}],
    ids=lambda e: next(iter(e)),
)
def test_API_11b_rating_with_server_owned_field_is_422(as_user: AsUser, extra: dict) -> None:
    casey, blake = as_user(TM_LEAD), as_user(TM_LEAD_2)
    mt = start_meeting(casey)["id"]
    join(blake, mt)
    to_conclude(casey, mt)
    before = strip_volatile(meeting_state(casey, mt))
    r = casey.put(mt_path(LEAD, mt, "/rating"), json={"rating": 3, **extra})
    assert_error(r, 422, "validation_error")
    after = meeting_state(casey, mt)
    assert strip_volatile(after) == before
    assert after["ratings"] == [] and after["average_rating"] is None
    # positive control: the same call without the extra field is accepted
    r = casey.put(mt_path(LEAD, mt, "/rating"), json={"rating": 3})
    assert r.status_code == 200, r.text
    assert r.json()["ratings"] == [{"user_id": TM_LEAD, "rating": 3}]


# ---------------------------------------------------------------------------
# API-11c: CSRF defence. Every state-changing request must be Content-Type: application/json; any other
# type is 415 with the error envelope and writes nothing (contracts.md section 5, "Timers and CSRF").
# ---------------------------------------------------------------------------
CSRF_IDS = {"t": LEAD, "m": "m3", "w": "2026-11-02", "i": "i1", "td": "t31", "owner": TM_LEAD}
CSRF_JSON_STATUS = {"make_issue": 201, "issue_create": 201, "issue_add_todo": 201, "meeting_start": 201}
CSRF_MEETING_SETUP = {  # endpoint -> section the meeting must be in before the call
    "meeting_join": "scorecard",
    "meeting_advance": "scorecard",
    "meeting_rating": "conclude",
    "meeting_end": "ids",
}
assert {e.name for e in WRITE_ENDPOINTS} >= set(CSRF_MEETING_SETUP) | set(CSRF_JSON_STATUS)


@pytest.mark.parametrize("endpoint", WRITE_ENDPOINTS, ids=lambda e: e.name)
def test_API_11c_non_json_content_type_is_415_and_nothing_is_written(as_user: AsUser, endpoint) -> None:
    casey = as_user(TM_LEAD)  # facilitator and attendee, so the JSON control is allowed
    caller = casey
    ids = dict(CSRF_IDS)
    if endpoint.name in CSRF_MEETING_SETUP:
        mt = start_meeting(casey)["id"]
        ids["mt"] = mt
        section = CSRF_MEETING_SETUP[endpoint.name]
        if section == "ids":
            advance(casey, mt, "scorecard")
        elif section == "conclude":
            to_conclude(casey, mt)
        if endpoint.name == "meeting_join":
            caller = as_user(TM_LEAD_2)  # not yet an attendee, so the JSON join is a real change
    payload = endpoint.payload(ids)
    body = "" if payload is None else json.dumps(payload)
    url = endpoint.url(ids)
    before = team_snapshot(casey, LEAD, LEAD_MEETING_PATHS)

    for content_type in ("text/plain", "text/plain;charset=UTF-8", "application/x-www-form-urlencoded"):
        r = caller.request(
            endpoint.method, url, content=body.encode(), headers={"Content-Type": content_type}
        )
        assert r.status_code == 415, f"{endpoint.name} as {content_type}: {r.status_code} {r.text}"
        error_code(r)  # the standard error envelope (contracts.md section 1)
        assert team_snapshot(casey, LEAD, LEAD_MEETING_PATHS) == before, content_type

    # positive control: the identical request as application/json is accepted
    r = caller.request(
        endpoint.method, url, content=body.encode(), headers={"Content-Type": "application/json"}
    )
    expected = CSRF_JSON_STATUS.get(endpoint.name, 200)
    assert r.status_code == expected, f"{endpoint.name} as application/json: {r.status_code} {r.text}"
    assert team_snapshot(casey, LEAD, LEAD_MEETING_PATHS) != before, "the JSON control must change state"


# ---------------------------------------------------------------------------
# API-11d: CSRF, origin rule (INT-14). Every port of localhost is the same *site*, so a page on
# http://localhost:4444 gets the SameSite=Lax cookie attached to a credentialed no-cors request, and a
# bodiless POST/DELETE passes the media-type rule of API-11c. A write whose Origin is present and not an
# allowed origin, or whose Sec-Fetch-Site is present and not same-origin/none, is 403 before any route runs.
# ---------------------------------------------------------------------------
CROSS_ORIGIN_HEADERS: list[Any] = [
    pytest.param({"Origin": FOREIGN_ORIGIN}, id="foreign_origin"),
    pytest.param({"Origin": "null"}, id="null_origin"),
    pytest.param({"Origin": WEB_ORIGIN + ".evil.example"}, id="suffixed_origin"),
    pytest.param({"Sec-Fetch-Site": "same-site"}, id="sec_fetch_same_site"),
    pytest.param({"Sec-Fetch-Site": "cross-site"}, id="sec_fetch_cross_site"),
    pytest.param({"Origin": WEB_ORIGIN, "Sec-Fetch-Site": "same-site"}, id="allowed_origin_but_same_site"),
    pytest.param(
        {"Origin": FOREIGN_ORIGIN, "Sec-Fetch-Site": "same-origin"}, id="foreign_origin_same_origin"
    ),
]


@pytest.mark.parametrize("headers", CROSS_ORIGIN_HEADERS)
def test_API_11d_cross_origin_bodiless_sign_out_is_403_and_session_survives(
    as_user: AsUser, headers: dict[str, str]
) -> None:
    casey = as_user(TM_LEAD)
    r = casey.delete("/api/session", headers=headers)  # no body, no Content-Type: passes the 415 rule
    assert_error(r, 403, "forbidden")
    assert get_ok(casey, "/api/me")["id"] == TM_LEAD, "the refused sign-out must not revoke the session"


@pytest.mark.parametrize("headers", CROSS_ORIGIN_HEADERS)
def test_API_11d_cross_origin_json_sign_in_is_403_and_sets_no_cookie(
    anon: httpx.Client, headers: dict[str, str]
) -> None:
    r = anon.post("/api/session", json={"user_id": TM_LEAD}, headers=headers)
    assert_error(r, 403, "forbidden")
    assert "l10_session" not in anon.cookies
    assert not [v for k, v in r.headers.multi_items() if k.lower() == "set-cookie"]
    assert_error(anon.get("/api/me"), 401, "unauthenticated")


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({"Origin": WEB_ORIGIN}, id="web_origin"),
        pytest.param({"Origin": WEB_ORIGIN, "Sec-Fetch-Site": "same-origin"}, id="web_origin_same_origin"),
        pytest.param({"Sec-Fetch-Site": "none"}, id="sec_fetch_none"),
        pytest.param({}, id="no_browser_headers"),
    ],
)
def test_API_11d_positive_control_same_origin_writes_work(
    anon: httpx.Client, headers: dict[str, str]
) -> None:
    r = anon.post("/api/session", json={"user_id": TM_LEAD}, headers=headers)
    assert r.status_code == 200, r.text
    assert get_ok(anon, "/api/me")["id"] == TM_LEAD
    r = anon.delete("/api/session", headers=headers)
    assert r.status_code == 204, r.text
    assert_error(anon.get("/api/me"), 401, "unauthenticated")


def test_API_11d_reads_are_not_affected_by_origin(as_user: AsUser) -> None:
    """Only state-changing methods are guarded; a cross-origin page cannot read the response anyway (no
    CORS headers are ever sent)."""
    casey = as_user(TM_LEAD)
    r = casey.get("/api/me", headers={"Origin": FOREIGN_ORIGIN, "Sec-Fetch-Site": "same-site"})
    assert r.status_code == 200, r.text
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_API_11d_foreign_origin_with_text_plain_is_403_not_415(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    before = team_snapshot(casey, LEAD)
    r = casey.post(
        "/api/teams/team_lead/issues",
        content=b'{"title": "CSRF"}',
        headers={"Content-Type": "text/plain", "Origin": FOREIGN_ORIGIN},
    )
    assert_error(r, 403, "forbidden")
    assert team_snapshot(casey, LEAD) == before


def test_API_11d_unauthenticated_foreign_origin_write_is_403_not_401(anon: httpx.Client) -> None:
    r = anon.post("/api/teams/team_lead/issues", json={"title": "CSRF"}, headers={"Origin": FOREIGN_ORIGIN})
    assert_error(r, 403, "forbidden")
    assert_error(anon.post("/api/teams/team_lead/issues", json={"title": "x"}), 401, "unauthenticated")


@pytest.mark.parametrize(
    ("headers", "status", "code"),
    [
        pytest.param([("Origin", WEB_ORIGIN), ("Origin", WEB_ORIGIN)], 403, "forbidden", id="origin_twice"),
        pytest.param(
            [("Origin", WEB_ORIGIN), ("Origin", FOREIGN_ORIGIN)], 403, "forbidden", id="origin_mixed"
        ),
        pytest.param(
            [("Sec-Fetch-Site", "same-origin"), ("Sec-Fetch-Site", "same-origin")],
            403,
            "forbidden",
            id="sec_fetch_site_twice",
        ),
        pytest.param([("Content-Type", "text/plain")], 415, "unsupported_media_type", id="json_and_text"),
        pytest.param([("Content-Type", "application/json")], 415, "unsupported_media_type", id="json_twice"),
    ],
)
def test_API_11d_repeated_guard_headers_are_refused(
    as_user: AsUser, headers: list[tuple[str, str]], status: int, code: str
) -> None:
    casey = as_user(TM_LEAD)
    before = team_snapshot(casey, LEAD)
    sent = [("Content-Type", "application/json"), *headers]
    r = casey.post("/api/teams/team_lead/issues", content=b'{"title": "Twice"}', headers=sent)
    assert_error(r, status, code)
    assert team_snapshot(casey, LEAD) == before
    # positive control: each header once is accepted
    once = casey.post(
        "/api/teams/team_lead/issues",
        content=b'{"title": "Once"}',
        headers={"Content-Type": "application/json", "Origin": WEB_ORIGIN, "Sec-Fetch-Site": "same-origin"},
    )
    assert once.status_code == 201, once.text


# ---------------------------------------------------------------------------
# PLAT-1: the proxy's body limit answers with the error envelope
# ---------------------------------------------------------------------------
def test_PLAT_1_proxy_refuses_oversized_body_with_json_envelope(fresh_seed: None) -> None:
    web_url = os.environ.get("WEB_URL", "http://localhost:3001").rstrip("/")
    with httpx.Client(base_url=web_url, timeout=15.0) as c:
        r = c.post("/api/session", content=OVERSIZED, headers={"Content-Type": "application/json"})
    assert_error(r, 413, "payload_too_large")
    assert r.headers["content-type"].startswith("application/json")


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
def test_API_14_last_write_wins(as_user: AsUser) -> None:
    blake, casey = as_user(TM_LEAD_2), as_user(TM_LEAD)
    path = "/api/teams/team_lead/measurables/m1/scores/2026-11-09"
    r1 = blake.put(path, json={"value": 12})
    assert r1.status_code == 200, r1.text
    assert r1.json() == {"measurable_id": "m1", "week_start": "2026-11-09", "value": 12, "status": "on_track"}
    r2 = casey.put(path, json={"value": 9})
    assert r2.status_code == 200, r2.text
    assert r2.json() == {"measurable_id": "m1", "week_start": "2026-11-09", "value": 9, "status": "off_track"}
    assert score_cell(blake, "m1", "2026-11-09") == r2.json()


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
    assert score_cell(blake, "m1", week) == r.json()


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
