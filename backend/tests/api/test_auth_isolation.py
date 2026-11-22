"""Team isolation and authentication: API-01, 07, 08, 08b, 09, 10, 22 (AUTH-1..AUTH-4, INT-8, INT-14)."""

from __future__ import annotations

import httpx
import pytest

from .helpers import (
    ADMIN,
    FOREIGN_ORIGIN,
    LEAD,
    LEAD_IDS,
    LEAD_MEETING_PATHS,
    MISSING_TEAM,
    NOWHERE_SUB_IDS,
    OBS_LEAD,
    OBS_SALES,
    OPS,
    OVERSIZED,
    SALES,
    SEED_NOW,
    SESSION_ENDPOINTS,
    SUBRESOURCE_ENDPOINTS,
    TEAM_ENDPOINTS,
    TM_LEAD,
    TM_LEAD_2,
    TM_OPS,
    TM_SALES,
    WEB_ORIGIN,
    WRITE_ENDPOINTS,
    AsUser,
    advance,
    assert_error,
    end,
    error_code,
    get_ok,
    http_client,
    join,
    meeting_state,
    mt_path,
    rate,
    server_ts,
    start_meeting,
    team_snapshot,
    to_conclude,
    ts,
    user_ref,
    ws_expect_close,
    ws_headers,
    ws_open,
)

pytestmark = pytest.mark.api


# ---------------------------------------------------------------------------
# API-01: a Team Member of Sales reads/writes Leadership -> 404 everywhere, same body as a missing team
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("endpoint", TEAM_ENDPOINTS, ids=lambda e: e.name)
def test_API_01_other_team_member_gets_404_on_every_team_endpoint(as_user: AsUser, endpoint) -> None:
    lead = as_user(TM_LEAD)
    before = team_snapshot(lead, LEAD, LEAD_MEETING_PATHS)
    sales = as_user(TM_SALES)

    r_other_team = endpoint.call(sales, LEAD_IDS)
    r_missing_team = endpoint.call(sales, {**LEAD_IDS, "t": MISSING_TEAM})

    assert_error(r_other_team, 404, "not_found")
    assert_error(r_missing_team, 404, "not_found")
    assert r_other_team.json() == r_missing_team.json(), (
        "INT-8: 404 body must not reveal that the team exists"
    )
    assert team_snapshot(lead, LEAD, LEAD_MEETING_PATHS) == before


def test_API_01_other_team_member_gets_404_on_mt2_summary_and_unsolved_list(as_user: AsUser) -> None:
    """The plan names meeting summaries explicitly: both seeded ones are hidden from Sales."""
    sales = as_user(TM_SALES)
    for path in (
        "/api/teams/team_lead/meetings/mt1/summary",
        "/api/teams/team_lead/meetings/mt2/summary",
        "/api/teams/team_lead/issues?status=unsolved",
    ):
        assert_error(sales.get(path), 404, "not_found")
        assert as_user(TM_LEAD).get(path).status_code == 200, (
            f"positive control: {path} exists for Leadership"
        )


def test_API_01_other_team_websocket_closes_4404_like_missing_team(as_user: AsUser) -> None:
    sales = as_user(TM_SALES)
    assert ws_expect_close(LEAD, ws_headers(sales)) == 4404
    assert ws_expect_close(MISSING_TEAM, ws_headers(sales)) == 4404
    ws, hello = ws_open(SALES, sales)  # positive control: the same session may open its own team's channel
    ws.close()
    assert hello["type"] == "hello"


def test_API_01_positive_control_own_team_is_readable(as_user: AsUser) -> None:
    """Guards against a vacuous pass: the same user reads its own team fine."""
    sales = as_user(TM_SALES)
    for e in TEAM_ENDPOINTS:
        if e.method == "GET" and not e.has_subresource:
            r = e.call(sales, {"t": SALES})
            assert r.status_code == 200, f"{e.name}: {r.status_code} {r.text}"
    assert get_ok(sales, "/api/teams/team_sales")["id"] == SALES
    assert [m["id"] for m in get_ok(sales, "/api/teams/team_sales/scorecard")["measurables"]] == ["m6"]
    assert [i["id"] for i in get_ok(sales, "/api/teams/team_sales/issues")] == ["i8"]


# ---------------------------------------------------------------------------
# API-01b: check order. Team access (404) comes before role (403), input (422) and state (409), so an
# Observer of ANOTHER team gets the same 404 as for a team that doesn't exist (contracts.md 1, INT-8).
# ---------------------------------------------------------------------------
SALES_IDS = {
    "t": SALES,
    "m": "m6",
    "w": "2026-11-02",
    "i": "i8",
    "td": "t40",
    "mt": "<started in the test>",
    "owner": TM_SALES,
}


@pytest.mark.parametrize("endpoint", WRITE_ENDPOINTS, ids=lambda e: e.name)
@pytest.mark.parametrize(
    ("observer", "target", "reader_id", "real_ids"),
    [
        pytest.param(OBS_SALES, LEAD, TM_LEAD, LEAD_IDS, id="u7_to_team_lead"),
        pytest.param(OBS_LEAD, SALES, TM_SALES, SALES_IDS, id="u5_to_team_sales"),
    ],
)
def test_API_01b_observer_of_another_team_gets_404_not_403(
    as_user: AsUser, endpoint, observer: str, target: str, reader_id: str, real_ids: dict
) -> None:
    reader = as_user(reader_id)
    ids = dict(real_ids)
    if target == SALES and endpoint.has_subresource and "{mt}" in endpoint.path:
        ids["mt"] = start_meeting(reader, SALES)["id"]  # a real, active Sales meeting
    extra = LEAD_MEETING_PATHS if target == LEAD else ()
    before = team_snapshot(reader, target, extra)
    caller = as_user(observer)

    r_other_team = endpoint.call(caller, ids)
    r_missing_team = endpoint.call(caller, {**ids, "t": MISSING_TEAM})

    assert_error(r_other_team, 404, "not_found")
    assert_error(r_missing_team, 404, "not_found")
    assert r_other_team.json() == r_missing_team.json(), "INT-8: the 404 must not reveal the team exists"
    assert team_snapshot(reader, target, extra) == before


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        pytest.param("POST", "/api/teams/{t}/issues", {"title": ""}, id="blank_issue_title"),
        pytest.param("POST", "/api/teams/{t}/issues", {"title": "x", "owner_id": "u1"}, id="mass_assignment"),
        pytest.param("PUT", "/api/teams/{t}/measurables/m1/scores/2026-11-10", {"value": 1}, id="not_monday"),
        pytest.param("POST", "/api/teams/{t}/issues/i6/solve", {"note": "again"}, id="already_solved"),
        pytest.param(
            "POST", "/api/teams/{t}/measurables/m2/scores/2026-11-02/issue", None, id="on_track_cell"
        ),
    ],
)
def test_API_01b_team_check_precedes_validation_and_state(
    as_user: AsUser, method: str, path: str, body: dict | None
) -> None:
    """An Observer of Sales sending invalid input or a state conflict to Leadership still gets the 404."""
    lead = as_user(TM_LEAD)
    before = team_snapshot(lead, LEAD, LEAD_MEETING_PATHS)
    u7 = as_user(OBS_SALES)
    kwargs = {} if body is None else {"json": body}
    r_other = u7.request(method, path.format(t=LEAD), **kwargs)
    r_missing = u7.request(method, path.format(t=MISSING_TEAM), **kwargs)
    assert_error(r_other, 404, "not_found")
    assert_error(r_missing, 404, "not_found")
    assert r_other.json() == r_missing.json()
    assert team_snapshot(lead, LEAD, LEAD_MEETING_PATHS) == before


def test_API_01b_observer_of_sales_cannot_start_or_rate_in_leadership(as_user: AsUser) -> None:
    """With a live Leadership meeting in Conclude, u7's start (would be 403/409) and rating (would be 403)
    are both 404, exactly like a team that doesn't exist."""
    casey = as_user(TM_LEAD)
    mt = start_meeting(casey)["id"]
    join(as_user(TM_LEAD_2), mt)
    to_conclude(casey, mt)
    before = team_snapshot(casey, LEAD, (*LEAD_MEETING_PATHS, mt_path(LEAD, mt)))
    u7 = as_user(OBS_SALES)

    for team in (LEAD, MISSING_TEAM):
        assert_error(u7.post(f"/api/teams/{team}/meetings"), 404, "not_found")
        assert_error(u7.put(mt_path(team, mt, "/rating"), json={"rating": 9}), 404, "not_found")
        assert_error(u7.post(mt_path(team, mt, "/join")), 404, "not_found")
    assert (
        u7.post("/api/teams/team_lead/meetings").json()
        == u7.post(f"/api/teams/{MISSING_TEAM}/meetings").json()
    )
    assert (
        u7.put(mt_path(LEAD, mt, "/rating"), json={"rating": 9}).json()
        == u7.put(mt_path(MISSING_TEAM, mt, "/rating"), json={"rating": 9}).json()
    )

    assert team_snapshot(casey, LEAD, (*LEAD_MEETING_PATHS, mt_path(LEAD, mt))) == before
    state = meeting_state(casey, mt)
    assert state["ratings"] == [] and [a["id"] for a in state["attendees"]] == [TM_LEAD_2, TM_LEAD]
    # positive control: in its own team the same Observer is refused for its role, with 403
    assert_error(u7.post("/api/teams/team_sales/meetings"), 403, "forbidden")


def test_API_01b_outsider_oversized_body_is_404_not_413(as_user: AsUser) -> None:
    lead = as_user(TM_LEAD)
    before = team_snapshot(lead, LEAD, LEAD_MEETING_PATHS)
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
    assert team_snapshot(lead, LEAD, LEAD_MEETING_PATHS) == before


# ---------------------------------------------------------------------------
# API-07: guessed sub-resource ids from another team, addressed through a team the caller CAN access
# ---------------------------------------------------------------------------
GUESSERS = [
    pytest.param(TM_OPS, OPS, id="tm_ops_via_team_ops"),
    pytest.param(ADMIN, SALES, id="admin_via_team_sales"),
]


@pytest.mark.parametrize("endpoint", SUBRESOURCE_ENDPOINTS, ids=lambda e: e.name)
@pytest.mark.parametrize(("user_id", "own_team"), GUESSERS)
def test_API_07_guessed_foreign_subresource_ids_give_404(
    as_user: AsUser, endpoint, user_id: str, own_team: str
) -> None:
    lead = as_user(TM_LEAD)
    before = team_snapshot(lead, LEAD, LEAD_MEETING_PATHS)
    admin = as_user(ADMIN)
    own_before = team_snapshot(admin, own_team)
    caller = as_user(user_id)
    owner = user_id  # an allowed owner in own_team (INT-6), so only the foreign id can fail
    foreign = {**LEAD_IDS, "t": own_team, "owner": owner}  # m1 / i1 / t12 / mt1 belong to Leadership
    nowhere = {**foreign, **NOWHERE_SUB_IDS}

    r_foreign = endpoint.call(caller, foreign)
    r_nowhere = endpoint.call(caller, nowhere)

    assert_error(r_foreign, 404, "not_found")
    assert_error(r_nowhere, 404, "not_found")
    assert r_foreign.json() == r_nowhere.json(), "INT-8: foreign id and unknown id must be indistinguishable"
    assert team_snapshot(lead, LEAD, LEAD_MEETING_PATHS) == before
    assert team_snapshot(admin, own_team) == own_before


def test_API_07_plan_cases_tm_ops_patch_t12_solve_i1_read_mt1(as_user: AsUser) -> None:
    lead = as_user(TM_LEAD)
    before = team_snapshot(lead, LEAD, LEAD_MEETING_PATHS)
    ops = as_user(TM_OPS)
    for team in (OPS, LEAD):
        assert_error(ops.patch(f"/api/teams/{team}/todos/t12", json={"done": True}), 404, "not_found")
        assert_error(
            ops.post(f"/api/teams/{team}/issues/i1/solve", json={"note": "guessed"}), 404, "not_found"
        )
        assert_error(ops.get(f"/api/teams/{team}/meetings/mt1"), 404, "not_found")
    after = team_snapshot(lead, LEAD, LEAD_MEETING_PATHS)
    assert after == before
    todos = {t["id"]: t for t in after["/api/teams/team_lead/todos"]["todos"]}
    assert todos["t12"]["done_at"] is None
    assert "i1" in [i["id"] for i in after["/api/teams/team_lead/issues?status=unsolved"]]


# ---------------------------------------------------------------------------
# API-08 / API-08b: the Admin is not a Sales member but can read and write there (INT-6)
# ---------------------------------------------------------------------------
def test_API_08_admin_non_member_reads_sales(as_user: AsUser) -> None:
    admin = as_user(ADMIN)
    detail = get_ok(admin, "/api/teams/team_sales")
    assert detail["id"] == SALES and detail["name"] == "Sales"
    scorecard = get_ok(admin, "/api/teams/team_sales/scorecard")
    assert [m["id"] for m in scorecard["measurables"]] == ["m6"]
    assert [i["id"] for i in get_ok(admin, "/api/teams/team_sales/issues")] == ["i8"]
    assert [t["id"] for t in get_ok(admin, "/api/teams/team_sales/todos")["todos"]] == ["t40"]
    assert [r["id"] for r in get_ok(admin, "/api/teams/team_sales/rocks")] == ["r6"]
    assert get_ok(admin, "/api/teams/team_sales/meetings/active") == {"meeting": None}


def test_API_08_admin_non_member_writes_sales(as_user: AsUser) -> None:
    admin = as_user(ADMIN)
    r = admin.put("/api/teams/team_sales/measurables/m6/scores/2026-11-09", json={"value": 55})
    assert r.status_code == 200, r.text
    assert r.json() == {"measurable_id": "m6", "week_start": "2026-11-09", "value": 55, "status": "on_track"}

    r = admin.patch("/api/teams/team_sales/issues/i8", json={"priority": 5})
    assert r.status_code == 200, r.text
    assert r.json()["priority"] == 5

    r = admin.patch("/api/teams/team_sales/todos/t40", json={"done": True})
    assert r.status_code == 200, r.text
    assert r.json()["done_at"] is not None

    r = admin.post("/api/teams/team_sales/issues/i8/solve", json={"note": "Paused paid ads"})
    assert r.status_code == 200, r.text
    assert r.json()["resolution_note"] == "Paused paid ads"

    state = start_meeting(admin, SALES)
    assert state["facilitator"] == user_ref(ADMIN)
    assert [a["id"] for a in state["attendees"]] == [ADMIN]
    to_conclude(admin, state["id"], SALES)
    assert rate(admin, state["id"], 7, SALES)["average_rating"] == 7.0
    summary = end(admin, state["id"], SALES)
    assert summary["attendee_ids"] == [ADMIN] and summary["rating"] == 7.0

    # persisted, as seen by a Sales member
    sales = as_user(TM_SALES)
    cell = [
        c
        for c in get_ok(sales, "/api/teams/team_sales/scorecard")["measurables"][0]["cells"]
        if c["week_start"] == "2026-11-09"
    ][0]
    assert cell["value"] == 55 and cell["status"] == "on_track"
    assert get_ok(sales, "/api/teams/team_sales/issues") == []
    assert [i["id"] for i in get_ok(sales, "/api/teams/team_sales/issues?status=solved")] == ["i8"]


def test_API_08b_admin_creates_issue_in_sales_owned_by_admin(as_user: AsUser) -> None:
    admin = as_user(ADMIN)
    r = admin.post("/api/teams/team_sales/issues", json={"title": "Admin raised in Sales"})
    assert r.status_code == 201, r.text
    issue = r.json()
    assert issue["owner"] == user_ref(ADMIN)
    assert issue["team_id"] == SALES and issue["title"] == "Admin raised in Sales"


def test_API_08b_admin_make_it_an_issue_in_sales_owned_by_admin(as_user: AsUser) -> None:
    admin = as_user(ADMIN)
    r = admin.post("/api/teams/team_sales/measurables/m6/scores/2026-11-02/issue")
    assert r.status_code == 201, r.text
    issue = r.json()
    assert issue["owner"] == user_ref(ADMIN)
    assert issue["title"] == "Qualified leads, week of Nov 2"
    assert issue["source"] == {
        "measurable_id": "m6",
        "measurable_name": "Qualified leads",
        "week_start": "2026-11-02",
    }
    listed = get_ok(as_user(TM_SALES), "/api/teams/team_sales/issues")
    assert [i["id"] for i in listed] == ["i8", issue["id"]]


# ---------------------------------------------------------------------------
# API-09: team switcher lists exactly the caller's teams, sorted by name
# ---------------------------------------------------------------------------
LEADERSHIP = {"id": LEAD, "name": "Leadership"}
OPERATIONS = {"id": OPS, "name": "Operations"}
SALES_T = {"id": SALES, "name": "Sales"}


@pytest.mark.parametrize(
    ("user_id", "expected"),
    [
        pytest.param(TM_LEAD_2, [LEADERSHIP, SALES_T], id="u2"),
        pytest.param(ADMIN, [LEADERSHIP, OPERATIONS, SALES_T], id="u1_admin_sees_all"),
        pytest.param("u5", [LEADERSHIP], id="u5_observer"),
        pytest.param("u4", [LEADERSHIP, OPERATIONS], id="u4"),
        pytest.param(TM_OPS, [OPERATIONS], id="u8"),
        pytest.param("u7", [SALES_T], id="u7_observer"),
    ],
)
def test_API_09_team_switcher_lists(as_user: AsUser, user_id: str, expected: list[dict]) -> None:
    assert get_ok(as_user(user_id), "/api/teams") == expected


# ---------------------------------------------------------------------------
# API-10: every non-public endpoint needs a session
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("endpoint", [*SESSION_ENDPOINTS, *TEAM_ENDPOINTS], ids=lambda e: e.name)
def test_API_10_unauthenticated_request_is_401(anon: httpx.Client, as_user: AsUser, endpoint) -> None:
    lead = as_user(TM_LEAD)
    before = team_snapshot(lead, LEAD, LEAD_MEETING_PATHS)
    r = endpoint.call(anon, LEAD_IDS)
    assert_error(r, 401, "unauthenticated")
    assert team_snapshot(lead, LEAD, LEAD_MEETING_PATHS) == before


@pytest.mark.parametrize("endpoint", [*SESSION_ENDPOINTS, *TEAM_ENDPOINTS], ids=lambda e: e.name)
def test_API_10_forged_session_cookie_is_401(as_user: AsUser, endpoint) -> None:
    lead = as_user(TM_LEAD)
    before = team_snapshot(lead, LEAD, LEAD_MEETING_PATHS)
    with http_client() as forged:
        forged.headers["Cookie"] = "l10_session=forged.u1.not-a-valid-signature"
        r = endpoint.call(forged, LEAD_IDS)
    assert_error(r, 401, "unauthenticated")
    assert team_snapshot(lead, LEAD, LEAD_MEETING_PATHS) == before


def _assert_ws_opens(team_id: str, client: httpx.Client, origin: str | None = WEB_ORIGIN) -> None:
    """Positive control for a rejection test: the same channel accepts a valid session and origin."""
    ws, hello = ws_open(team_id, client, origin)
    ws.close()
    assert hello["type"] == "hello"


@pytest.mark.parametrize("path", ["/api/health", "/api/users", "/api/clock", "/openapi.json", "/docs"])
def test_API_10_public_surface_needs_no_session(anon: httpx.Client, path: str) -> None:
    r = anon.get(path)
    assert r.status_code == 200, f"{path}: {r.status_code} {r.text}"
    if path == "/docs":
        assert "text/html" in r.headers.get("content-type", "")
        return
    body = r.json()
    expected_shape = {
        "/api/health": lambda b: b == {"status": "ok"},
        "/api/users": lambda b: [u["id"] for u in b] == [f"u{k}" for k in range(1, 10)],
        "/api/clock": lambda b: server_ts(b["now"]) >= ts(SEED_NOW),
        "/openapi.json": lambda b: "/api/health" in b["paths"],
    }[path]
    assert expected_shape(body), body


# ---------------------------------------------------------------------------
# API-22: WebSocket handshake rules
# ---------------------------------------------------------------------------
def test_API_10_API_22_ws_without_session_cookie_closes_4401(as_user: AsUser) -> None:
    assert ws_expect_close(LEAD, ws_headers(None, WEB_ORIGIN)) == 4401
    _assert_ws_opens(LEAD, as_user(TM_LEAD))


def test_API_22_ws_with_forged_cookie_closes_4401(as_user: AsUser) -> None:
    headers = {"Cookie": "l10_session=forged.u1.bad", "Origin": WEB_ORIGIN}
    assert ws_expect_close(LEAD, headers) == 4401
    _assert_ws_opens(LEAD, as_user(ADMIN))


@pytest.mark.parametrize(
    ("user_id", "team_id", "own_team"),
    [
        pytest.param(TM_SALES, LEAD, SALES, id="sales_member_to_lead"),
        pytest.param(TM_OPS, LEAD, OPS, id="ops_member_to_lead"),
        pytest.param("u5", SALES, LEAD, id="lead_observer_to_sales"),
        pytest.param(TM_LEAD, MISSING_TEAM, LEAD, id="unknown_team"),
    ],
)
def test_API_22_ws_to_inaccessible_team_closes_4404(
    as_user: AsUser, user_id: str, team_id: str, own_team: str
) -> None:
    client = as_user(user_id)
    assert ws_expect_close(team_id, ws_headers(client)) == 4404
    _assert_ws_opens(own_team, client)


def test_API_22_ws_to_other_teams_active_meeting_closes_4404(as_user: AsUser) -> None:
    """The plan's case: connecting to another team's meeting channel while it is live."""
    lead = as_user(TM_LEAD)
    start_meeting(lead, LEAD)
    assert ws_expect_close(LEAD, ws_headers(as_user(TM_SALES))) == 4404
    _assert_ws_opens(LEAD, as_user(TM_LEAD_2))


@pytest.mark.parametrize("origin", ["https://evil.example", "null", WEB_ORIGIN + ".evil.example"])
def test_API_22_ws_with_foreign_origin_closes_4403(as_user: AsUser, origin: str) -> None:
    casey = as_user(TM_LEAD)
    assert ws_expect_close(LEAD, ws_headers(casey, origin)) == 4403
    _assert_ws_opens(LEAD, casey, WEB_ORIGIN)


def test_API_22c_foreign_origin_closes_4403_before_session_and_team_checks(as_user: AsUser) -> None:
    """INT-14 for the WebSocket: a foreign Origin gets the same 4403 whether or not the caller is signed
    in and whether or not the team exists, so the close code reveals nothing about the victim."""
    casey = as_user(TM_LEAD)
    for team, client in (
        (LEAD, casey),  # signed in, accessible team
        (MISSING_TEAM, casey),  # signed in, no such team
        (LEAD, None),  # not signed in
    ):
        code = ws_expect_close(team, ws_headers(client, FOREIGN_ORIGIN), timeout=5)
        assert code == 4403, (team, client is not None, code)


def test_API_22b_ws_without_origin_but_with_session_is_accepted(as_user: AsUser) -> None:
    """contracts.md section 4: a missing Origin is accepted (only a present, foreign one is refused)."""
    casey = as_user(TM_LEAD)
    headers = ws_headers(casey, origin=None)
    assert "Origin" not in headers
    ws, hello = ws_open(LEAD, casey, origin=None)
    ws.close()
    assert hello["type"] == "hello" and hello["meeting"] is None
    # and the session check still applies when Origin is absent
    assert ws_expect_close(LEAD, ws_headers(None, origin=None)) == 4401


def test_API_22_positive_control_authorized_sockets_get_hello(as_user: AsUser) -> None:
    for user_id, team_id in ((TM_LEAD, LEAD), ("u5", LEAD), (ADMIN, SALES), (ADMIN, OPS)):
        ws, hello = ws_open(team_id, as_user(user_id))
        ws.close()
        assert hello["type"] == "hello" and hello["meeting"] is None


def test_API_22_rejected_socket_never_sees_meeting_data(as_user: AsUser) -> None:
    """A 4404 close must happen before any snapshot is sent, even while a meeting is live and changing."""
    lead = as_user(TM_LEAD)
    state = start_meeting(lead, LEAD)
    advance(lead, state["id"], "scorecard")
    sales = as_user(TM_SALES)
    assert ws_expect_close(LEAD, ws_headers(sales)) == 4404
    assert error_code(sales.get(f"/api/teams/team_lead/meetings/{state['id']}")) == "not_found"
