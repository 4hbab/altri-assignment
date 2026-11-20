"""Harness for the rules report tests (RT-21..23, REP-03).

Contracts: docs/contracts.md section 2 (app.rules_report, app.seed).

The database at DATABASE_URL is reseeded directly with `python -m app.seed --reset` (no API needed). Expected
values come from the committed answer key and from the independent oracle in tests/oracle/, which this harness
imports read-only. Never edit tests/oracle/ or tests/fixtures/ to match the app.

The constants mirror backend/tests/conftest.py (same env vars, same defaults). They are recomputed
here because pytest loads several `conftest` modules and `from conftest import ...` is ambiguous.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from psycopg.conninfo import conninfo_to_dict

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
SEED_NOW = "2026-11-11T15:00:00Z"


def libpq_url(url: str) -> str:
    """contracts.md section 2: DATABASE_URL is a libpq URL; drop a SQLAlchemy `+driver` if one was given."""
    return re.sub(r"^(postgres(?:ql)?)\+[A-Za-z0-9_]+://", r"\1://", url)


DATABASE_URL = libpq_url(os.environ.get("DATABASE_URL", "postgresql://l10:l10@localhost:5433/l10_test"))
FIXTURE_PATH = REPO_ROOT / "tests" / "fixtures" / "expected_rules_report.default.json"
VERIFY_SH = REPO_ROOT / "scripts" / "verify.sh"

# build_report() runs in this process and reads "the configured database": point it at the test database
# before any test module imports app.*.
os.environ.setdefault("DATABASE_URL", DATABASE_URL)

sys.path.insert(0, str(REPO_ROOT / "tests" / "oracle"))
from expected_report import compute, parse_ts  # noqa: E402  (the independent oracle, read-only)

SEED: dict[str, Any] = json.loads((REPO_ROOT / "seed.json").read_text())


def _env(**extra: str) -> dict[str, str]:
    return {**os.environ, "DATABASE_URL": DATABASE_URL, **extra}


def run_module(module: str, *args: str, app_now: str | None = SEED_NOW) -> subprocess.CompletedProcess[str]:
    """`python -m <module> [args]` with the test interpreter, cwd=backend. app_now=None unsets APP_NOW."""
    env = _env()
    if app_now is None:
        env.pop("APP_NOW", None)
    else:
        env["APP_NOW"] = app_now
    proc = subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, (
        f"python -m {module} {' '.join(args)} exited {proc.returncode}\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    return proc


@pytest.fixture(scope="session", autouse=True)
def _refuse_non_test_database() -> None:
    """The report tests reseed with `--reset` (truncate and reload): only ever against a `*_test` database."""
    name = str(conninfo_to_dict(DATABASE_URL).get("dbname") or "")
    if not name.endswith("_test"):
        pytest.exit(
            f"refusing to run the report tests against database {name!r} (DATABASE_URL={DATABASE_URL!r}): "
            "its name must end in '_test'. Point DATABASE_URL at the test stack, e.g. "
            "postgresql://l10:l10@localhost:5433/l10_test",
            returncode=4,
        )


@pytest.fixture(scope="module")
def seeded() -> None:
    """A freshly seeded database (what the brief calls 'freshly seeded'). Report tests only read."""
    run_module("app.seed", "--reset")


@pytest.fixture(scope="session")
def oracle() -> Callable[[str], dict[str, Any]]:
    def _at(now: str) -> dict[str, Any]:
        return dict(compute(SEED, parse_ts(now)))

    return _at


@pytest.fixture(scope="session")
def oracle_on() -> Callable[[dict[str, Any], str], dict[str, Any]]:
    """The oracle on a modified copy of the seed (the database was changed directly, REP-01e)."""

    def _at(seed: dict[str, Any], now: str) -> dict[str, Any]:
        return dict(compute(seed, parse_ts(now)))

    return _at


@pytest.fixture(scope="session")
def fixture_report() -> dict[str, Any]:
    return dict(json.loads(FIXTURE_PATH.read_text()))


@pytest.fixture(scope="session")
def verify_report_dates() -> list[str]:
    """The REPORT_DATES block of scripts/verify.sh, parsed."""
    text = VERIFY_SH.read_text()
    start = text.index('REPORT_DATES="') + len('REPORT_DATES="')
    end = text.index('"', start)
    return [line.strip() for line in text[start:end].splitlines() if line.strip()]


@pytest.fixture(scope="session")
def utc_instant() -> Callable[[str], datetime]:
    return parse_ts  # type: ignore[no-any-return]


@pytest.fixture(scope="session")
def run_cli() -> Callable[..., subprocess.CompletedProcess[str]]:
    return run_module


def strict_diff(expected: Any, actual: Any, path: str = "$") -> list[str]:
    """Like scripts/compare_rules_report.py: structural diff with strict JSON types (8 != 8.0, 1 != True)."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        out: list[str] = []
        for k in sorted(set(expected) | set(actual), key=str):
            if k not in actual:
                out.append(f"{path}.{k}: missing")
            elif k not in expected:
                out.append(f"{path}.{k}: unexpected key")
            else:
                out += strict_diff(expected[k], actual[k], f"{path}.{k}")
        return out
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: expected {expected!r} got {actual!r}"]
        out = []
        for i, (e, a) in enumerate(zip(expected, actual, strict=True)):
            out += strict_diff(e, a, f"{path}[{i}]")
        return out
    if type(expected) is not type(actual):
        return [f"{path}: type {type(expected).__name__} expected, got {type(actual).__name__} ({actual!r})"]
    if expected != actual:
        return [f"{path}: expected {expected!r} got {actual!r}"]
    return []


@pytest.fixture(scope="session")
def assert_same() -> Callable[[Any, Any], None]:
    def _assert(expected: Any, actual: Any) -> None:
        problems = strict_diff(expected, actual)
        assert not problems, f"{len(problems)} differences:\n" + "\n".join(problems[:60])

    return _assert


@pytest.fixture(scope="session")
def seed() -> dict[str, Any]:
    return SEED


@pytest.fixture(scope="session")
def database_url() -> str:
    return DATABASE_URL
