"""A database integrity refusal the API's own checks missed is a 409 envelope, not a 500 (defence in depth
behind migration 0002's role triggers). In-process, no database: the probe route raises the error itself."""

from __future__ import annotations

import psycopg.errors
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.main import create_app

pytestmark = pytest.mark.unit


def test_API_11e_integrity_error_becomes_a_409_conflict_envelope() -> None:
    app = create_app(Settings(app_env="production", database_url="postgresql://nobody@127.0.0.1:1/none_test"))

    @app.get("/__probe/integrity")
    def probe() -> None:
        raise IntegrityError("INSERT ...", {}, psycopg.errors.CheckViolation("trg_issues_owner_can_write"))

    r = TestClient(app, raise_server_exceptions=False).get("/__probe/integrity")
    assert r.status_code == 409
    body = r.json()
    assert body["error"]["code"] == "conflict"
    assert "trg_" not in r.text, "the constraint name stays in the log"
