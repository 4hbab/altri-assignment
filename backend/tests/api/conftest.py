"""Fixtures for the black-box API tests. Plain helpers are in helpers.py.

The shared fixtures `as_user`, `anon` and `fresh_seed` come from backend/tests/conftest.py:
every test starts from a freshly reset seed with the clock pinned to 2026-11-11T15:00:00Z.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import httpx
import pytest

from .helpers import LEAD, LEAD_MEETING_PATHS, TM_LEAD, SocketPool, team_snapshot


@pytest.fixture
def sockets() -> Iterator[SocketPool]:
    """Open authorized WebSockets with `sockets.open(team_id, client)`; all are closed at teardown."""
    pool = SocketPool()
    yield pool
    pool.close_all()


@pytest.fixture
def lead_reader(as_user: Callable[[str], httpx.Client]) -> httpx.Client:
    """An authorized Leadership Team Member used to re-read state after refused writes."""
    return as_user(TM_LEAD)


@pytest.fixture
def lead_snapshot(lead_reader: httpx.Client) -> Callable[[], dict]:
    def take() -> dict:
        return team_snapshot(lead_reader, LEAD, LEAD_MEETING_PATHS)

    return take
