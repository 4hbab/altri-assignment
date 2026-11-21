"""The REST API: one router module per area, all authorization in `deps`, bodies parsed by `body`.

Read `deps.py` (check order, team scoping) and `body.py` (why bodies and parameters are parsed inside the
route) before adding a route. `register_routers` refuses to build an app whose routes break that pattern
(`check_route_pattern`), so a route cannot accidentally answer 422 before 404/403.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from starlette.routing import BaseRoute

from . import issues, meetings, realtime, scorecard, session, teams, todos
from .body import install_openapi
from .deps import team_context

# `realtime` holds only the team WebSocket. It is not an APIRoute, so the route checks below skip it; its
# handshake does its own session, team and Origin checks (app/api/realtime.py).
ROUTERS: tuple[APIRouter, ...] = (
    session.router,
    teams.router,
    scorecard.router,
    issues.router,
    todos.router,
    meetings.router,
    realtime.router,
)

# (path, parameter name) pairs allowed a type other than `str`. Empty on purpose: a typed path or query
# parameter is validated by FastAPI before the route's authorization runs.
TYPED_PARAMETER_ALLOW_LIST: frozenset[tuple[str, str]] = frozenset()


def _parameters(dependant: Dependant) -> Iterator[Any]:
    """Every path and query parameter of the route and of its dependencies (e.g. TeamCtx's team_id)."""
    yield from dependant.path_params
    yield from dependant.query_params
    for dep in dependant.dependencies:
        yield from _parameters(dep)


def _calls(dependant: Dependant) -> Iterator[Any]:
    for dep in dependant.dependencies:
        yield dep.call
        yield from _calls(dep)


def route_pattern_problems(routes: Iterable[BaseRoute]) -> list[str]:
    """Every way the given routes break the app/api pattern (see body.py and deps.py):
    - no Pydantic body parameter (bodies are parsed by parse_body after authorization);
    - path and query parameters are plain `str` (parsed in the route after authorization);
    - a route depends on `team_context` exactly when its path has `{team_id}`."""
    problems: list[str] = []
    for route in routes:
        if not isinstance(route, APIRoute):
            continue
        where = f"{','.join(sorted(route.methods or ()))} {route.path}"
        if route.body_field is not None:
            problems.append(f"{where}: declares a body parameter; take `raw: RawBody` and call parse_body")
        for param in _parameters(route.dependant):
            if param.field_info.annotation is not str and (route.path, param.name) not in (
                TYPED_PARAMETER_ALLOW_LIST
            ):
                problems.append(f"{where}: parameter {param.name!r} must be `str`, parsed in the route")
        scoped = any(call is team_context for call in _calls(route.dependant))
        if scoped != ("{team_id}" in route.path):
            problems.append(f"{where}: `{{team_id}}` routes, and only they, must depend on TeamCtx")
    return problems


def check_route_pattern(routes: Iterable[BaseRoute]) -> None:
    problems = route_pattern_problems(routes)
    if problems:
        raise RuntimeError("app/api routes break the authorization pattern:\n  " + "\n  ".join(problems))


def register_routers(app: FastAPI) -> None:
    for router in ROUTERS:
        check_route_pattern(router.routes)
        app.include_router(router)
    install_openapi(app)
