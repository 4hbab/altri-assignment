"""The REST API: one router module per area, all authorization in `deps`, bodies parsed by `body`.

Read `deps.py` (check order, team scoping) and `body.py` (why bodies are parsed inside the route) before
adding a route.
"""

from __future__ import annotations

from fastapi import FastAPI

from . import session, teams
from .body import install_openapi


def register_routers(app: FastAPI) -> None:
    app.include_router(session.router)
    app.include_router(teams.router)
    install_openapi(app)
