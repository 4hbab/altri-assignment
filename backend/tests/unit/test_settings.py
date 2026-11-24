"""Settings parsing (contracts.md section 2, "app/main.py"; requirements.md section 2; INT-4, INT-14)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.config import Settings

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "raw",
    ["2026-11-11T15:00:00Z", "2026-11-11T15:00:00+00:00", "2026-11-11T09:00:00-06:00", "2026-11-11T15:00:00"],
    ids=["z", "plus_zero", "chicago_offset", "naive_is_utc"],
)
def test_INT_4_app_now_is_a_utc_instant(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    """APP_NOW is defined as UTC: an offset is converted, a naive value is taken as UTC (never local)."""
    monkeypatch.setenv("APP_NOW", raw)
    now = Settings().app_now
    assert now == datetime(2026, 11, 11, 15, 0, 0, tzinfo=UTC)
    assert now.utcoffset() is not None and now.utcoffset().total_seconds() == 0  # type: ignore[union-attr]


def test_INT_14_default_allowed_origins_are_the_compose_stack_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Fail closed: the test port (3001) is trusted only when ALLOWED_ORIGINS says so (test/native stacks).
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    assert set(Settings().allowed_origins) == {"http://localhost:3000", "http://127.0.0.1:3000"}


def test_INT_14_allowed_origins_from_the_environment_are_split_and_normalized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ALLOWED_ORIGINS", " http://localhost:3001/ ,http://127.0.0.1:3001")
    assert Settings().allowed_origins == ["http://localhost:3001", "http://127.0.0.1:3001"]
