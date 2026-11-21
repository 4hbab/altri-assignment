"""Hardening from the full security audit (.security-audit/run-1, REPORT.md section 6).

In-process checks: none of these routes touches the database before answering.
- No trailing-slash redirect built from the client's Host header (redirect_slashes=False).
- Every /api HTTP response carries `Cache-Control: no-store` (shared browsers via the user switcher).
- The test clock refuses instants that would overflow clock and week math (APP_ENV=test only).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

UNREACHABLE_DB = "postgresql://nobody:nothing@127.0.0.1:1/none_test"


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app(Settings(app_env="test", database_url=UNREACHABLE_DB))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def test_AUDIT_01_no_redirect_built_from_the_host_header(client: TestClient) -> None:
    r = client.get("/api/health/", headers={"Host": "evil.example"}, follow_redirects=False)
    assert r.status_code == 404
    assert "location" not in r.headers
    assert r.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("path", ["/api/health", "/api/no-such-route"])
def test_AUDIT_02_api_responses_are_never_cached(client: TestClient, path: str) -> None:
    r = client.get(path)
    assert r.headers.get("cache-control") == "no-store", (path, r.status_code, r.headers)


def test_AUDIT_02_docs_outside_api_keep_default_caching(client: TestClient) -> None:
    assert "cache-control" not in client.get("/openapi.json").headers


@pytest.mark.parametrize(
    ("path", "now"),
    [
        ("/api/__test__/clock", "9999-12-31T23:59:59Z"),
        ("/api/__test__/clock", "0001-01-01T00:00:00+01:00"),
        ("/api/__test__/clock", "1999-12-31T23:59:59Z"),
        ("/api/__test__/reset", "2100-01-01T00:00:01Z"),
    ],
)
def test_AUDIT_03_test_clock_refuses_out_of_range_instants(client: TestClient, path: str, now: str) -> None:
    r = client.post(path, json={"now": now})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "validation_error"
