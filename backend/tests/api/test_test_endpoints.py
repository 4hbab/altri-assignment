"""API-24: test-only endpoints exist only when APP_ENV=test (contracts.md section 4 "Test-only", INT-4).
PLAT-1a: the default docker-compose.yml never sets APP_ENV=test and re-anchors the clock on `up`.

Builds the app in-process; the imports live inside the tests so collection works before the app exists.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import pytest

from .helpers import BACKEND_DIR, DATABASE_URL, REPO_ROOT, error_code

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


def _import_app() -> tuple[Any, Any]:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.config import Settings
    from app.main import create_app

    return Settings, create_app


@pytest.mark.parametrize(
    "env_value", [None, "development", "production"], ids=["unset", "development", "production"]
)
def test_API_24_app_env_from_the_environment(monkeypatch: pytest.MonkeyPatch, env_value: str | None) -> None:
    """contracts.md section 2: `app_env` defaults to "production"; only "test" mounts /api/__test__."""
    from fastapi.testclient import TestClient

    Settings, create_app = _import_app()
    if env_value is None:
        monkeypatch.delenv("APP_ENV", raising=False)
    else:
        monkeypatch.setenv("APP_ENV", env_value)
    settings = Settings(database_url=DATABASE_URL, session_secret="api-24-" + "s" * 32)
    assert settings.app_env == (env_value or "production")

    app = create_app(settings)
    paths = _route_paths(app)
    assert "/api/health" in paths, sorted(paths)
    assert not [p for p in paths if p.startswith("/api/__test__")], sorted(paths)
    client = TestClient(app)
    for method, path, body in TEST_ROUTES:
        r = client.request(method, path, json=body)
        assert r.status_code == 404, f"{method} {path} with APP_ENV={env_value}: {r.status_code} {r.text}"
        assert error_code(r) == "not_found"


def test_API_24_app_env_test_from_the_environment_mounts_test_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Positive control for the environment-driven cases above."""
    Settings, create_app = _import_app()
    monkeypatch.setenv("APP_ENV", "test")
    settings = Settings(database_url=DATABASE_URL, session_secret="api-24-" + "s" * 32)
    assert settings.app_env == "test"
    paths = _route_paths(create_app(settings))
    for _, path, _ in TEST_ROUTES:
        assert path in paths, sorted(paths)


# ---------------------------------------------------------------------------
# PLAT-1a: docker-compose.yml (what graders run) never enables the test-only routes, and its one-shot
# `seed` service re-anchors the clock (`--anchor-clock`) before `api` starts (contracts.md 2, INT-4).
# ---------------------------------------------------------------------------
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"
TEST_VALUE = re.compile(r"""^\s*["']?(test|\$\{APP_ENV:?-test\})["']?\s*$""")
# Every APP_ENV the default stack sets must be exactly this literal: no interpolation (`${APP_ENV:-...}`
# could be turned into `test` from the shell), no other value.
PRODUCTION = "production"


def _compose_text() -> str:
    if not COMPOSE_FILE.is_file():
        pytest.fail(
            f"PLAT-1a: {COMPOSE_FILE} does not exist yet. `docker compose up` must start Postgres, the "
            "API and the web app from it, with a one-shot `seed` service running `python -m app.seed "
            "--anchor-clock` before `api`, and no service setting APP_ENV=test."
        )
    return COMPOSE_FILE.read_text()


def _env_pairs(environment: Any) -> list[tuple[str, str]]:
    if environment is None:
        return []
    if isinstance(environment, dict):
        return [(str(k), "" if v is None else str(v)) for k, v in environment.items()]
    pairs = []
    for item in environment:
        key, _, value = str(item).partition("=")
        pairs.append((key.strip(), value))
    return pairs


def _env_file_pairs(env_file: Any) -> list[tuple[str, str]]:
    files = [env_file] if isinstance(env_file, str | dict) else list(env_file or [])
    pairs = []
    for f in files:
        path = Path(f["path"] if isinstance(f, dict) else f)
        path = path if path.is_absolute() else COMPOSE_FILE.parent / path
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.removeprefix("export ").partition("=")
                pairs.append((key.strip(), value))
    return pairs


def _command_text(service: dict[str, Any]) -> str:
    parts = []
    for key in ("entrypoint", "command"):
        value = service.get(key)
        parts.append(" ".join(map(str, value)) if isinstance(value, list) else str(value or ""))
    return " ".join(parts)


def test_PLAT_1a_default_compose_never_sets_app_env_test_and_seeds_with_anchor_clock() -> None:
    text = _compose_text()
    try:
        import yaml  # PyYAML is optional; without it a careful text check runs instead
    except ImportError:
        yaml = None

    if yaml is None:
        assert not re.search(r"""APP_ENV["']?\s*[:=]\s*["']?(test\b|\$\{APP_ENV:?-test\})""", text), (
            "docker-compose.yml sets APP_ENV=test"
        )
        values = re.findall(r"""(?m)^\s*-?\s*["']?APP_ENV["']?\s*[:=]\s*(.*?)\s*$""", text)
        assert values, "docker-compose.yml must set APP_ENV explicitly"
        bad = [v for v in values if v.strip("\"'") != PRODUCTION or "$" in v]
        assert not bad, f"every APP_ENV in docker-compose.yml must be exactly {PRODUCTION!r}: {bad}"
        seed_block = re.search(r"(?ms)^  seed:\s*\n(.*?)(?=^  \S|\Z)", text)
        assert seed_block, "docker-compose.yml needs a `seed` service"
        assert "--anchor-clock" in seed_block.group(1), "the seed service must run --anchor-clock"
        api_block = re.search(r"(?ms)^  api:\s*\n(.*?)(?=^  \S|\Z)", text)
        assert api_block and re.search(
            r"seed:\s*\n\s*condition:\s*service_completed_successfully", api_block.group(1)
        ), "api must depend on seed with condition: service_completed_successfully"
        return

    doc = yaml.safe_load(text)
    services = doc.get("services") or {}
    assert services, "docker-compose.yml has no services"
    offenders = []
    not_production = []
    for name, svc in services.items():
        svc = svc or {}
        for key, value in _env_pairs(svc.get("environment")) + _env_file_pairs(svc.get("env_file")):
            if key == "APP_ENV" and TEST_VALUE.match(value):
                offenders.append(f"{name}: APP_ENV={value}")
            if key == "APP_ENV" and value != PRODUCTION:
                not_production.append(f"{name}: APP_ENV={value!r}")
    assert not offenders, f"the default stack must never set APP_ENV=test: {offenders}"
    assert not not_production, (
        f"every service setting APP_ENV must set exactly {PRODUCTION!r} (no interpolation): {not_production}"
    )
    for name in ("seed", "api"):
        env = dict(_env_pairs((services.get(name) or {}).get("environment")))
        assert env.get("APP_ENV") == PRODUCTION, f"{name} must set APP_ENV={PRODUCTION} explicitly: {env}"

    assert "seed" in services, f"docker-compose.yml needs a one-shot `seed` service: {sorted(services)}"
    seed_cmd = _command_text(services["seed"] or {})
    assert "app.seed" in seed_cmd and "--anchor-clock" in seed_cmd, f"seed service runs: {seed_cmd!r}"

    assert "api" in services, f"docker-compose.yml needs an `api` service: {sorted(services)}"
    depends = (services["api"] or {}).get("depends_on") or {}
    assert isinstance(depends, dict) and (depends.get("seed") or {}).get("condition") == (
        "service_completed_successfully"
    ), f"api must start after seed completes: depends_on={depends!r}"
