"""Route coverage and the authorization pattern, checked on the app's own route table (no stack needed).

API-10c  every /api route except the documented public set requires a session (depends on current_user).
API-02c  every operation under /api/teams/{team_id} is in helpers.TEAM_ENDPOINTS, and every state-changing
         one is in WRITE_ENDPOINTS, so API-01/01b/02/07/10 can never silently miss a route.
API-01b  (pattern) no app/api route declares a Pydantic body or a typed path/query parameter, and exactly the
         `{team_id}` routes depend on TeamCtx; register_routers refuses to start otherwise.
API-25   (components) the OpenAPI document never mentions FastAPI's HTTPValidationError; a request body
         model whose name collides with a different schema is an error.
"""

# No `from __future__ import annotations`: the probe routes below need real annotations for FastAPI.
import re
import sys
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest

from .helpers import BACKEND_DIR, TEAM_ENDPOINTS, WRITE_ENDPOINTS

pytestmark = pytest.mark.api

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

PUBLIC = {("GET", "/api/health"), ("GET", "/api/clock"), ("GET", "/api/users"), ("POST", "/api/session")}


@pytest.fixture(scope="module")
def app() -> Any:
    from app.config import Settings
    from app.main import create_app

    # The engine is lazy: building the app opens no connection. Production mode: no test-only routes.
    return create_app(Settings(app_env="production", database_url="postgresql://unused@localhost:1/unused"))


def _api_routes(app: Any) -> list[Any]:
    """Every APIRoute under /api: the app's own, plus those of the app/api routers (FastAPI 0.165 lists an
    included router as one lazy entry in app.routes). Cross-checked against the OpenAPI document, so a
    router registered some other way cannot hide from these tests."""
    from fastapi.routing import APIRoute

    from app.api import ROUTERS

    routes = [r for r in app.routes if isinstance(r, APIRoute)]
    routes += [r for router in ROUTERS for r in router.routes if isinstance(r, APIRoute)]
    routes = [r for r in routes if r.path.startswith("/api/")]
    walked = {(m, r.path) for r in routes for m in r.methods}
    documented = {
        (m.upper(), path)
        for path, item in app.openapi()["paths"].items()
        if path.startswith("/api/")
        for m in item
    }
    assert documented <= walked, f"routes outside app.routes and app.api.ROUTERS: {documented - walked}"
    return routes


def _calls(dependant: Any) -> Iterator[Any]:
    for dep in dependant.dependencies:
        yield dep.call
        yield from _calls(dep)


def _norm(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{}", path.split("?", 1)[0])


def test_API_10c_every_non_public_api_route_requires_a_session(app: Any) -> None:
    from app.api.deps import current_user

    seen_public = set()
    for route in _api_routes(app):
        for method in route.methods:
            op = (method, route.path)
            if op in PUBLIC:
                seen_public.add(op)
                continue
            assert any(c is current_user for c in _calls(route.dependant)), f"{op} needs no session"
    assert seen_public == PUBLIC, "positive control: the public surface exists"


def test_API_02c_every_team_operation_is_in_the_endpoint_tables(app: Any) -> None:
    known = {(e.method, _norm(e.path)) for e in TEAM_ENDPOINTS}
    writes = {(e.method, _norm(e.path)) for e in WRITE_ENDPOINTS}
    team_ops = []
    for route in _api_routes(app):
        if not route.path.startswith("/api/teams/{team_id}"):
            continue
        for method in route.methods:
            op = (method, _norm(route.path))
            team_ops.append(op)
            assert op in known, f"{op} is not in helpers.TEAM_ENDPOINTS, so the isolation tests skip it"
            if method != "GET":
                assert op in writes, f"{op} changes state but is not in WRITE_ENDPOINTS"
    assert ("PUT", "/api/teams/{}/measurables/{}/scores/{}") in team_ops, "positive control"


def test_API_01b_pattern_app_routes_follow_the_authorization_pattern(app: Any) -> None:
    from app.api import route_pattern_problems

    assert route_pattern_problems(_api_routes(app)) == []


def test_API_01b_pattern_violations_are_detected() -> None:
    from fastapi import APIRouter
    from pydantic import BaseModel

    from app.api import check_route_pattern, route_pattern_problems
    from app.api.deps import TeamCtx

    class Body(BaseModel):
        title: str

    router = APIRouter()

    @router.post("/api/teams/{team_id}/declared-body")
    def declared_body(ctx: TeamCtx, body: Body) -> None: ...

    @router.get("/api/teams/{team_id}/typed/{week}")
    def typed_param(ctx: TeamCtx, week: date) -> None: ...

    @router.get("/api/teams/{team_id}/unscoped")
    def unscoped() -> None: ...

    problems = route_pattern_problems(router.routes)
    assert len(problems) == 3, problems
    assert any("declared-body" in p and "body parameter" in p for p in problems)
    assert any("'week'" in p for p in problems)
    assert any("unscoped" in p and "TeamCtx" in p for p in problems)
    with pytest.raises(RuntimeError):
        check_route_pattern(router.routes)


def test_API_25_openapi_has_no_fastapi_validation_schema(app: Any) -> None:
    import json

    doc = app.openapi()
    assert "HTTPValidationError" not in json.dumps(doc)
    assert "ValidationError" not in doc["components"]["schemas"]
    for path, item in doc["paths"].items():
        for method, op in item.items():
            response = op.get("responses", {}).get("422")
            if response is not None:
                schema = response["content"]["application/json"]["schema"]
                assert schema == {"$ref": "#/components/schemas/ErrorOut"}, (method, path)


def test_API_25_body_model_name_collision_is_an_error() -> None:
    from pydantic import BaseModel

    from app.api import body as body_module
    from app.api.body import json_body
    from app.config import Settings
    from app.main import create_app

    class ErrorOut(BaseModel):  # same name as the error envelope's schema, different shape
        unrelated: int

    probe = create_app(Settings(app_env="production", database_url="postgresql://unused@localhost:1/unused"))
    try:

        @probe.post("/api/probe", openapi_extra=json_body(ErrorOut))
        def probe_route() -> None: ...

        with pytest.raises(ValueError, match="collision"):
            probe.openapi()
    finally:
        body_module._BODY_MODELS.pop("ErrorOut", None)
