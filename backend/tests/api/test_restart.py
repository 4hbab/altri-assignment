"""API-21b: the clock anchor is a DB row, so a restarted API keeps the clock and timer (INT-4, MT-5, MT-7)."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable
from datetime import timedelta

import httpx
import pytest

from .helpers import (
    REPO_ROOT,
    TM_LEAD,
    advance_clock,
    assert_timer_consistent,
    http_client,
    login,
    meeting_state,
    poll_until,
    server_now,
    start_meeting,
    ts,
)

pytestmark = [pytest.mark.api, pytest.mark.restart]

AsUser = Callable[[str], httpx.Client]

DEFAULT_RESTART_CMD = (
    "docker compose -p l10-verify -f docker-compose.yml -f docker-compose.test.yml restart api"
)
RESTART_API_CMD = os.environ.get("RESTART_API_CMD", DEFAULT_RESTART_CMD)
HEALTH_TIMEOUT_S = 120.0


def _healthy() -> bool:
    with http_client() as c:
        r = c.get("/api/health", timeout=2.0)
        return r.status_code == 200 and r.json() == {"status": "ok"}


@pytest.mark.timeout(300)
def test_API_21b_clock_and_timer_survive_api_restart(as_user: AsUser) -> None:
    casey = as_user(TM_LEAD)
    started = start_meeting(casey)
    advanced_to = ts(advance_clock(400))
    before = meeting_state(casey, started["id"])
    assert before["over_time"] is True and before["section_elapsed_seconds"] >= 400

    wall_start = time.monotonic()
    proc = subprocess.run(
        RESTART_API_CMD, shell=True, cwd=REPO_ROOT, capture_output=True, text=True, timeout=180, check=False
    )
    assert proc.returncode == 0, f"RESTART_API_CMD failed ({proc.returncode}): {proc.stdout}\n{proc.stderr}"
    poll_until(_healthy, timeout=HEALTH_TIMEOUT_S, what="/api/health after restart")
    wall_elapsed = timedelta(seconds=time.monotonic() - wall_start)

    now_after = server_now()
    assert now_after >= advanced_to, f"clock rewound on restart: {now_after} < {advanced_to}"
    assert now_after <= advanced_to + wall_elapsed + timedelta(seconds=30), (
        f"clock jumped ahead on restart: {now_after} vs {advanced_to} + {wall_elapsed}"
    )

    reader = login(http_client(), TM_LEAD)  # a fresh session, in case sessions are per process
    try:
        after = meeting_state(reader, started["id"])
    finally:
        reader.close()
    assert after["status"] == "active"
    assert after["section"] == "scorecard"
    assert after["started_at"] == started["started_at"]
    assert after["section_started_at"] == started["section_started_at"]
    assert after["section_elapsed_seconds"] >= 0
    assert after["section_elapsed_seconds"] >= before["section_elapsed_seconds"]
    assert after["over_time"] is True
    assert_timer_consistent(after)
