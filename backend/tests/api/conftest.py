"""Fixtures for the black-box API tests. Plain helpers (WebSocket, concurrency, polling, snapshots,
seed-derived expectations) live in helpers.py so test modules can import them.

The shared fixtures `as_user`, `anon` and `fresh_seed` come from backend/tests/conftest.py:
every test starts from a freshly reset seed with the clock pinned to 2026-11-11T15:00:00Z.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from .helpers import SocketPool


@pytest.fixture
def sockets() -> Iterator[SocketPool]:
    """Open authorized WebSockets with `sockets.open(team_id, client)`; all are closed at teardown."""
    pool = SocketPool()
    yield pool
    pool.close_all()
