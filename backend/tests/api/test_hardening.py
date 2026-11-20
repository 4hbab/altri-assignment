"""Input and CSRF hardening found in review (AUTH-5, INT-8, INT-14, contracts.md section 1), black-box.

AUTH-5   a NUL byte in a path id is the same 404 as an unknown id; in a body string it is 422 (never 500).
API-11   a score sent as a numeric string, padded or in exponent form, is 422 (JSON numbers only).
API-01b  an outsider's oversized body to another team is the team 404, not 413.
API-11d  a foreign Origin is 403 before the media-type rule (415) and before authentication (401);
         repeated Origin / Sec-Fetch-Site headers are 403 and a repeated Content-Type is 415.
API-26b  signing in again on the same browser revokes the previous session cookie.
PLAT-1   the proxy refuses a body over the API's limit with the JSON error envelope, not an HTML page.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable

import httpx
import pytest

from .helpers import (
    MISSING_TEAM,
    OBS_SALES,
    TM_LEAD,
    TM_LEAD_2,
    WEB_ORIGIN,
    assert_error,
    get_ok,
    http_client,
    login,
    raw_request,
)

pytestmark = pytest.mark.api

AsUser = Callable[[str], httpx.Client]

FOREIGN_ORIGIN = "http://localhost:4444"
OVERSIZED = json.dumps({"title": "x" * (70 * 1024)})
TEAM_PAGE = ("", "/scorecard", "/issues", "/issues?status=solved", "/todos", "/rocks")


def lead_state(client: httpx.Client) -> dict:
    """Everything the Leadership team page shows (these cases touch no meeting)."""
    return {p: get_ok(client, f"/api/teams/team_lead{p}") for p in TEAM_PAGE}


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
    before = lead_state(casey)
    kwargs = {} if body is None else {"json": body}
    r_nul = casey.request(method, nul_path, **kwargs)
    r_unknown = casey.request(method, unknown_path, **kwargs)
    assert_error(r_nul, 404, "not_found")
    assert r_nul.json() == r_unknown.json(), "a NUL id is just an id that does not exist"
    assert lead_state(casey) == before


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
    before = lead_state(casey)
    err = assert_error(casey.request(method, path, json=body), 422, "validation_error")
    assert [d["field"] for d in err["error"]["details"]] == [field]
    assert lead_state(casey) == before


def test_AUTH_5_nul_in_sign_in_user_id_is_422(anon: httpx.Client) -> None:
    r = anon.post("/api/session", json={"user_id": "u\u0000"})
    assert_error(r, 422, "validation_error")
    assert "l10_session" not in anon.cookies


# ---------------------------------------------------------------------------
# API-11: scores are JSON numbers, never strings
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("raw", ['" 12 "', '"1e3"', '"12.5"', '"NaN"', "[12]", '{"v": 1}'])
def test_API_11_score_as_string_or_container_is_422(as_user: AsUser, raw: str) -> None:
    blake = as_user(TM_LEAD_2)
    before = lead_state(blake)
    path = "/api/teams/team_lead/measurables/m1/scores/2026-11-09"
    err = assert_error(raw_request(blake, "PUT", path, f'{{"value": {raw}}}'), 422, "validation_error")
    assert [d["field"] for d in err["error"]["details"]] == ["value"]
    assert lead_state(blake) == before


# ---------------------------------------------------------------------------
# API-01b: an outsider's oversized body is the team 404
# ---------------------------------------------------------------------------
def test_API_01b_outsider_oversized_body_is_404_not_413(as_user: AsUser) -> None:
    lead = as_user(TM_LEAD)
    before = lead_state(lead)
    u7 = as_user(OBS_SALES)
    headers = {"Content-Type": "application/json"}
    r_other = u7.post("/api/teams/team_lead/issues", content=OVERSIZED, headers=headers)
    r_missing = u7.post(f"/api/teams/{MISSING_TEAM}/issues", content=OVERSIZED, headers=headers)
    assert_error(r_other, 404, "not_found")
    assert r_other.json() == r_missing.json()
    # positive control: a writer of the team gets the size refusal
    assert_error(
        lead.post("/api/teams/team_lead/issues", content=OVERSIZED, headers=headers), 413, "payload_too_large"
    )
    assert lead_state(lead) == before


# ---------------------------------------------------------------------------
# API-11d: the origin rule comes first; repeated headers are refused
# ---------------------------------------------------------------------------
def test_API_11d_foreign_origin_with_text_plain_is_403_not_415(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    before = lead_state(casey)
    r = casey.post(
        "/api/teams/team_lead/issues",
        content=b'{"title": "CSRF"}',
        headers={"Content-Type": "text/plain", "Origin": FOREIGN_ORIGIN},
    )
    assert_error(r, 403, "forbidden")
    assert lead_state(casey) == before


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
    before = lead_state(casey)
    sent = [("Content-Type", "application/json"), *headers]
    r = casey.post("/api/teams/team_lead/issues", content=b'{"title": "Twice"}', headers=sent)
    assert_error(r, status, code)
    assert lead_state(casey) == before
    # positive control: each header once is accepted
    once = casey.post(
        "/api/teams/team_lead/issues",
        content=b'{"title": "Once"}',
        headers={"Content-Type": "application/json", "Origin": WEB_ORIGIN, "Sec-Fetch-Site": "same-origin"},
    )
    assert once.status_code == 201, once.text


# ---------------------------------------------------------------------------
# API-26b: signing in again revokes the previous session
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# PLAT-1: the proxy's body limit answers with the error envelope
# ---------------------------------------------------------------------------
def test_PLAT_1_proxy_refuses_oversized_body_with_json_envelope(fresh_seed: None) -> None:
    web_url = os.environ.get("WEB_URL", "http://localhost:3001").rstrip("/")
    with httpx.Client(base_url=web_url, timeout=15.0) as c:
        r = c.post("/api/session", content=OVERSIZED, headers={"Content-Type": "application/json"})
    assert_error(r, 413, "payload_too_large")
    assert r.headers["content-type"].startswith("application/json")
