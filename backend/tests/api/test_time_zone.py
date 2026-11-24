"""INT-19: the business rules run in one constant company time zone (app/domain/time.py COMPANY_TZ).

API-24b  the API refuses to start on a database whose company is stored in another zone ...... INT-19
"""

from __future__ import annotations

import sys
from typing import Any

import psycopg
import pytest

from .helpers import BACKEND_DIR, DATABASE_URL


def _app() -> Any:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.config import Settings
    from app.main import create_app

    return create_app(Settings(app_env="production", database_url=DATABASE_URL))


def test_API_24b_startup_refuses_a_company_in_another_time_zone(fresh_seed: None) -> None:
    from fastapi.testclient import TestClient

    with TestClient(_app()) as client:  # control: the seeded company is in America/Chicago
        assert client.get("/api/health").status_code == 200
    try:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute("UPDATE companies SET timezone = 'Europe/London'")
        with pytest.raises(RuntimeError, match="Europe/London"), TestClient(_app()):
            pass
    finally:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute("UPDATE companies SET timezone = 'America/Chicago'")
