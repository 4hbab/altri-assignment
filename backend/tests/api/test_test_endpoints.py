"""API-24: test-only endpoints exist only when APP_ENV=test (contracts.md section 4 "Test-only", INT-4).

Builds the app in-process; the imports live inside the tests so collection works before the app exists.
"""

from __future__ import annotations

import sys
from typing import Any

import pytest

from .helpers import BACKEND_DIR, DATABASE_URL, error_code

pytestmark = pytest.mark.api

TEST_ROUTES = [
    ("POST", "/api/__test__/reset", {"now": "2026-11-11T15:00:00Z"}),
    ("POST", "/api/__test__/clock", {"now": "2030-01-01T00:00:00Z"}),
    ("POST", "/api/__test__/clock/advance", {"seconds": 3600}),
]


def _build_app(app_env: str) -> Any:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.config import Settings
    from app.main import create_app

    settings = Settings(app_env=app_env, database_url=DATABASE_URL, session_secret="api-24-" + "s" * 32)
    return create_app(settings)


def _route_paths(app: Any, prefix: str = "") -> set[str]:
    """Every route path, descending into mounted sub-applications and routers."""
    paths: set[str] = set()
    for route in getattr(app, "routes", []):
        path = prefix + str(getattr(route, "path", ""))
        paths.add(path)
        inner = getattr(route, "app", None)
        if getattr(route, "routes", None) or getattr(inner, "routes", None):
            paths |= _route_paths(route if getattr(route, "routes", None) else inner, path)
    return paths


@pytest.mark.parametrize("app_env", ["production"])
def test_API_24_test_only_routes_are_not_mounted_outside_test(app_env: str) -> None:
    from fastapi.testclient import TestClient

    app = _build_app(app_env)
    paths = _route_paths(app)
    assert "/api/health" in paths, f"the real API must be mounted: {sorted(paths)}"
    assert not [p for p in paths if p.startswith("/api/__test__")], sorted(paths)

    client = TestClient(app)  # no lifespan: unmatched routes must not need the database
    for method, path, body in TEST_ROUTES:
        r = client.request(method, path, json=body)
        assert r.status_code == 404, f"{method} {path} in {app_env}: {r.status_code} {r.text}"
        assert error_code(r) == "not_found"


def test_API_24_test_only_routes_are_mounted_in_test_env() -> None:
    """Positive control, so the production check cannot pass because the routes never existed."""
    paths = _route_paths(_build_app("test"))
    for _, path, _ in TEST_ROUTES:
        assert path in paths, f"{path} missing in APP_ENV=test: {sorted(paths)}"
