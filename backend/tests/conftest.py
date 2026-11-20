"""Shared test harness. See docs/contracts.md section 6 and docs/verification/README.md.

- Unit tests (tests/unit) need nothing from here.
- API tests are black-box: they talk HTTP/WebSocket to the test stack at API_URL.
- DB tests talk raw SQL to DATABASE_URL.
Every API/DB/report test starts from a freshly reset seed with the clock pinned to SEED_NOW.
"""
from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED = json.loads((REPO_ROOT / "seed.json").read_text())
SEED_NOW = "2026-11-11T15:00:00Z"

API_URL = os.environ.get("API_URL", "http://localhost:8001").rstrip("/")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://l10:l10@localhost:5433/l10_test")
WEB_ORIGIN = os.environ.get("WEB_ORIGIN", os.environ.get("WEB_URL", "http://localhost:3001")).rstrip("/")

# Seed principals (docs/verification/test-plan.md section 2)
ADMIN = "u1"          # admin, member of team_lead only
TM_LEAD = "u3"        # team member, team_lead
TM_LEAD_2 = "u2"      # team member, team_lead + team_sales
TM_LEAD_3 = "u4"      # team member, team_lead + team_ops
OBS_LEAD = "u5"       # observer, team_lead
TM_SALES = "u6"       # team member, team_sales
OBS_SALES = "u7"      # observer, team_sales
TM_OPS = "u8"         # team member, team_ops


def http_client() -> httpx.Client:
    return httpx.Client(base_url=API_URL, timeout=15.0)


def login(client: httpx.Client, user_id: str) -> httpx.Client:
    r = client.post("/api/session", json={"user_id": user_id})
    assert r.status_code == 200, f"login as {user_id} failed: {r.status_code} {r.text}"
    assert "l10_session" in client.cookies, "login must set the l10_session cookie"
    return client


def reset_stack(now: str | None = None) -> None:
    with http_client() as c:
        r = c.post("/api/__test__/reset", json={"now": now} if now else {})
        assert r.status_code == 204, f"test reset failed (is APP_ENV=test?): {r.status_code} {r.text}"


def set_clock(now: str) -> str:
    with http_client() as c:
        r = c.post("/api/__test__/clock", json={"now": now})
        assert r.status_code == 200, r.text
        return str(r.json()["now"])


def advance_clock(seconds: int) -> str:
    with http_client() as c:
        r = c.post("/api/__test__/clock/advance", json={"seconds": seconds})
        assert r.status_code == 200, r.text
        return str(r.json()["now"])


def error_code(response: httpx.Response) -> str:
    """The error envelope's code (docs/contracts.md section 1)."""
    body = response.json()
    assert set(body) == {"error"}, f"not an error envelope: {body}"
    assert {"code", "message", "details"} <= set(body["error"]), body
    return str(body["error"]["code"])


@pytest.fixture
def fresh_seed() -> Iterator[None]:
    """Reseed and pin the clock before the test."""
    reset_stack()
    yield


@pytest.fixture
def as_user(fresh_seed: None) -> Iterator[Callable[[str], httpx.Client]]:
    """Factory for logged-in clients, one per user (separate cookie jars)."""
    clients: list[httpx.Client] = []

    def make(user_id: str) -> httpx.Client:
        c = login(http_client(), user_id)
        clients.append(c)
        return c

    yield make
    for c in clients:
        c.close()


@pytest.fixture
def anon(fresh_seed: None) -> Iterator[httpx.Client]:
    with http_client() as c:
        yield c
