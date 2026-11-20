"""API-01b (check order, INT-8; contracts.md section 1) for the authorization building blocks themselves.

401 -> team 404 -> resource 404 -> 403 -> 422 -> 409. The black-box API-01b cases need the step-5 routes;
this test pins the pattern those routes follow (app/api/body.py, app/api/deps.py) with a probe write
route added to an in-process app built by create_app against the test database, so it fails if FastAPI
ever validates a body before the authorization dependencies run.
"""

# No `from __future__ import annotations`: the probe route below is defined inside a fixture with local
# imports, and FastAPI must see its real (not stringified) annotations.
import sys
from collections.abc import Iterator
from typing import Any

import pytest

from .helpers import BACKEND_DIR, DATABASE_URL, LEAD, MISSING_TEAM, OBS_LEAD, OBS_SALES, TM_LEAD, error_code

pytestmark = pytest.mark.api

PROBE = "/api/teams/{t}/issues/{i}/__probe"


@pytest.fixture
def client(fresh_seed: None) -> Iterator[Any]:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from fastapi.testclient import TestClient

    from app.api.body import RawBody, json_body, parse_body
    from app.api.deps import DB, TeamCtx, get_in_team, require_writer
    from app.api.schemas import StrictBody, Title
    from app.config import Settings
    from app.errors import conflict
    from app.main import create_app
    from app.models import Issue

    class ProbeBody(StrictBody):
        title: Title

    app = create_app(Settings(app_env="production", database_url=DATABASE_URL))

    @app.post("/api/teams/{team_id}/issues/{issue_id}/__probe", openapi_extra=json_body(ProbeBody))
    def probe(ctx: TeamCtx, db: DB, raw: RawBody, issue_id: str) -> dict[str, str]:
        get_in_team(db, Issue, ctx.team_id, issue_id)
        require_writer(ctx)
        parse_body(ProbeBody, raw)
        raise conflict("probe reached the state check")

    with TestClient(app) as c:
        yield c


def _login(client: Any, user_id: str) -> None:
    client.cookies.clear()
    r = client.post("/api/session", json={"user_id": user_id})
    assert r.status_code == 200, r.text


INVALID = {"title": "", "owner_id": "u1"}  # blank title AND a server-owned field


def _call(client: Any, team: str, issue: str, body: Any = INVALID) -> Any:
    return client.post(PROBE.format(t=team, i=issue), json=body)


def test_API_01b_check_order_unauthenticated_is_401_first(client: Any) -> None:
    r = _call(client, MISSING_TEAM, "i_nope")
    assert r.status_code == 401 and error_code(r) == "unauthenticated", r.text


def test_API_01b_check_order_outsider_invalid_body_is_404_like_missing_team(client: Any) -> None:
    _login(client, OBS_SALES)  # Observer of Sales, not a Leadership member
    garbage = {"content": b"{not json", "headers": {"Content-Type": "application/json"}}
    for kwargs in ({"json": INVALID}, garbage):
        r_other = client.post(PROBE.format(t=LEAD, i="i1"), **kwargs)
        r_missing = client.post(PROBE.format(t=MISSING_TEAM, i="i1"), **kwargs)
        assert r_other.status_code == 404 and error_code(r_other) == "not_found", r_other.text
        assert r_other.json() == r_missing.json(), "INT-8: the 404 must not reveal the team exists"


def test_API_01b_check_order_unknown_resource_is_404_before_403(client: Any) -> None:
    _login(client, OBS_LEAD)
    r = _call(client, LEAD, "i_nope")
    assert r.status_code == 404 and error_code(r) == "not_found", r.text
    r_foreign = _call(client, LEAD, "i8")  # a Sales Issue addressed through Leadership
    assert r_foreign.json() == r.json(), "a foreign id is indistinguishable from an unknown one"


def test_API_01b_check_order_observer_invalid_body_is_403_before_422(client: Any) -> None:
    _login(client, OBS_LEAD)
    r = _call(client, LEAD, "i1")
    assert r.status_code == 403 and error_code(r) == "forbidden", r.text


def test_API_01b_check_order_writer_invalid_body_is_422_then_valid_body_reaches_409(client: Any) -> None:
    _login(client, TM_LEAD)
    r = _call(client, LEAD, "i1")
    assert r.status_code == 422 and error_code(r) == "validation_error", r.text
    fields = sorted(d["field"] for d in r.json()["error"]["details"])
    assert fields == ["owner_id", "title"], r.text
    r = _call(client, LEAD, "i1", {"title": "  fine  "})
    assert r.status_code == 409 and error_code(r) == "conflict", r.text


def test_API_01b_check_order_probe_body_is_documented(client: Any) -> None:
    doc = client.get("/openapi.json").json()
    op = doc["paths"]["/api/teams/{team_id}/issues/{issue_id}/__probe"]["post"]
    assert op["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ProbeBody"
    }
    assert doc["components"]["schemas"]["ProbeBody"]["additionalProperties"] is False
