"""FastAPI application factory (contracts.md section 2, "app/main.py").

    uvicorn --factory app.main:create_app

`create_app(settings)` wires the error envelope, the CSRF write guard (403 cross-origin / 415 non-JSON,
INT-14), the database and the routers (app/api). The unauthenticated `/api/__test__/*` routes are mounted
only when `settings.app_env == "test"`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import Engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from . import clock
from .api import register_routers
from .broadcast import WebSocketBroadcaster
from .config import Settings
from .db import get_db, make_engine, make_session_factory
from .docs_page import register_docs
from .domain.time import COMPANY_TZ
from .errors import NoStoreApiMiddleware, WriteGuardMiddleware, install_error_handlers
from .models import Company

API_VERSION = "0.1.0"


class HealthOut(BaseModel):
    status: str


class ClockOut(BaseModel):
    now: str


def register_public_routes(app: FastAPI) -> None:
    @app.get("/api/health", tags=["public"])
    def health() -> HealthOut:
        """Liveness only: no database access, so it answers while the database is still starting."""
        return HealthOut(status="ok")

    @app.get("/api/clock", tags=["public"])
    def get_clock(db: Annotated[Session, Depends(get_db)]) -> ClockOut:
        """The server's application clock (INT-4), millisecond precision, so browsers can compute an
        offset."""
        return ClockOut(now=clock.format_ts_ms(clock.now(db)))


logger = logging.getLogger(__name__)


def check_company_time_zone(engine: Engine) -> None:
    """INT-19: the week, day and quarter rules run in one constant zone, COMPANY_TZ (app/domain/time.py),
    because the product has one company. Refuse to serve a database whose company is stored in another
    zone instead of silently computing its weeks in the wrong one.

    An unreachable database is not this check's failure: the API still starts, so /api/health answers
    while the database comes up (every other route needs it anyway). The seed refuses another zone too,
    so data loaded by `python -m app.seed` is always checked."""
    try:
        with engine.connect() as conn:
            zones = set(conn.execute(select(Company.timezone)).scalars())
    except OperationalError as exc:
        logger.warning("company time zone not checked: database unreachable at startup (%s)", exc.orig)
        return
    other = sorted(zones - {COMPANY_TZ.key})
    if other:
        raise RuntimeError(
            f"companies.timezone is {', '.join(other)}, but the business rules run in {COMPANY_TZ.key}"
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings)
    # In-process fan-out to the team WebSockets (app/broadcast.py). The registry is per process, so the
    # API runs as ONE uvicorn worker; several would need a shared bus such as Postgres LISTEN/NOTIFY.
    broadcaster = WebSocketBroadcaster()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        check_company_time_zone(engine)
        broadcaster.bind(asyncio.get_running_loop())
        yield
        broadcaster.shutdown()
        engine.dispose()

    app = FastAPI(
        title="Level 10 Meeting API",
        version=API_VERSION,
        openapi_url="/openapi.json",
        docs_url=None,  # app/docs_page.py: pinned Swagger UI with SRI and a CSP
        redoc_url=None,
        # No 307 to the trailing-slash variant: Starlette builds that absolute URL from the client's Host
        # header (security audit run-1 hardening). Unknown paths get the 404 envelope instead.
        redirect_slashes=False,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.broadcaster = broadcaster

    install_error_handlers(app)
    app.add_middleware(WriteGuardMiddleware, allowed_origins=settings.allowed_origins)
    app.add_middleware(NoStoreApiMiddleware)

    # The public probes and the test-only routes are registered on the app itself: FastAPI's include_router
    # adds a lazy wrapper whose routes are not listed in app.routes, and API-24 inspects app.routes for
    # them. Feature routers (app/api) are included normally.
    register_public_routes(app)
    register_docs(app)
    register_routers(app)
    if settings.is_test:
        from . import testing

        testing.register(app)
    return app
