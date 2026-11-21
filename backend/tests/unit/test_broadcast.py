"""The real-time broadcaster (app/broadcast.py) with fake WebSockets: no network, no database.

- API-49c: a socket whose send never completes stalls only its own sender; it is closed with 1013 when its
  queue overflows (QUEUE_SIZE messages behind) or when one send takes longer than SEND_TIMEOUT_S.
- `close_session` closes the sockets of that session only (sign-out, re-sign-in).
- A registration that races sign-out or the test reset is refused: the broadcaster remembers revoked
  session ids for REVOKED_TTL_S and counts resets, so a socket authorized just before the revocation or
  reset but registered just after it is closed 4401 instead of receiving team data.
- At most MAX_SOCKETS_PER_SESSION open sockets per session; the next one is closed 4429.

Each test runs its own event loop with `asyncio.run`; the broadcaster's thread-side calls
(`attach`, `invalidate`, `close_session`, `reset`) are made from the loop thread, which
`loop.call_soon_threadsafe` allows.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any, cast

import pytest
from starlette.websockets import WebSocket

from app import broadcast
from app.broadcast import Connection, WebSocketBroadcaster

pytestmark = pytest.mark.unit

TEAM = "team_lead"
HELLO: dict[str, Any] = {"type": "hello", "server_now": "2026-11-11T15:00:00.000Z", "meeting": None}


class FakeWebSocket:
    """Records what is sent and the close code. `hang=True`: send_text never completes."""

    def __init__(self, hang: bool = False) -> None:
        self.hang = hang
        self.sent: list[dict[str, Any]] = []
        self.close_codes: list[int] = []

    async def send_text(self, text: str) -> None:
        if self.hang:
            await asyncio.Event().wait()  # never set
        self.sent.append(json.loads(text))

    async def close(self, code: int = 1000) -> None:
        self.close_codes.append(code)

    @property
    def closed_with(self) -> int | None:
        return self.close_codes[0] if self.close_codes else None


def _run(scenario: Callable[[WebSocketBroadcaster], Awaitable[None]]) -> None:
    async def main() -> None:
        b = WebSocketBroadcaster()
        b.bind(asyncio.get_running_loop())
        try:
            await scenario(b)
        finally:
            b.shutdown()
            await _settle()

    asyncio.run(main())


async def _settle(seconds: float = 0.02) -> None:
    """Let scheduled callbacks, sender tasks and close tasks run."""
    for _ in range(5):
        await asyncio.sleep(seconds / 5)


def _conn(b: WebSocketBroadcaster, ws: FakeWebSocket, session: str = "s1", team: str = TEAM) -> Connection:
    """A connection as realtime.py builds it: the reset generation is read BEFORE authorization."""
    return Connection(cast(WebSocket, ws), team, session, b.generation)


async def _attach(b: WebSocketBroadcaster, conn: Connection) -> None:
    b.attach(conn, HELLO)
    await _settle()


# ------------------------------------------------------------------------------------------ API-49c


def test_API_49c_hung_socket_does_not_block_peers_and_is_closed_1013_on_overflow() -> None:
    async def scenario(b: WebSocketBroadcaster) -> None:
        slow_ws, fast_ws = FakeWebSocket(hang=True), FakeWebSocket()
        slow, fast = _conn(b, slow_ws, "s_slow"), _conn(b, fast_ws, "s_fast")
        await _attach(b, slow)  # its sender takes the hello and hangs in send_text
        await _attach(b, fast)
        for _ in range(broadcast.QUEUE_SIZE):
            b.invalidate(TEAM, ["issues"])
        await _settle()
        assert slow_ws.closed_with is None, "a full queue alone is not an overflow"
        assert len(fast_ws.sent) == 1 + broadcast.QUEUE_SIZE, "the peer is not blocked"

        b.invalidate(TEAM, ["issues"])  # offer QUEUE_SIZE + 1 after the hello: overflow
        await _settle()
        assert slow_ws.closed_with == broadcast.CLOSE_TRY_AGAIN == 1013
        assert len(fast_ws.sent) == 2 + broadcast.QUEUE_SIZE
        assert fast_ws.closed_with is None

        b.invalidate(TEAM, ["todos"])
        await _settle()
        assert fast_ws.sent[-1] == {"type": "invalidate", "resources": ["todos"]}
        assert slow_ws.close_codes == [1013], "closed once"

    _run(scenario)


def test_API_49c_send_that_times_out_closes_only_that_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(broadcast, "SEND_TIMEOUT_S", 0.05)

    async def scenario(b: WebSocketBroadcaster) -> None:
        slow_ws, fast_ws = FakeWebSocket(hang=True), FakeWebSocket()
        await _attach(b, _conn(b, slow_ws, "s_slow"))
        await _attach(b, _conn(b, fast_ws, "s_fast"))
        await _settle(0.2)
        assert slow_ws.closed_with == 1013
        b.invalidate(TEAM, ["rocks"])
        await _settle()
        assert fast_ws.sent == [HELLO, {"type": "invalidate", "resources": ["rocks"]}]
        assert fast_ws.closed_with is None

    _run(scenario)


# ------------------------------------------------------------------------------------------ sessions


def test_API_26b_close_session_closes_only_that_sessions_sockets() -> None:
    async def scenario(b: WebSocketBroadcaster) -> None:
        a_lead, a_sales, other = FakeWebSocket(), FakeWebSocket(), FakeWebSocket()
        await _attach(b, _conn(b, a_lead, "s1", TEAM))
        await _attach(b, _conn(b, a_sales, "s1", "team_sales"))
        await _attach(b, _conn(b, other, "s2", TEAM))
        b.close_session("s1")
        await _settle()
        assert a_lead.closed_with == 4401 and a_sales.closed_with == 4401
        assert other.closed_with is None
        b.invalidate(TEAM, ["issues"])
        await _settle()
        assert other.sent[-1] == {"type": "invalidate", "resources": ["issues"]}
        assert a_lead.sent == [HELLO], "nothing after the close"
        assert len(b.connections(TEAM)) == 1

    _run(scenario)


def test_API_26b_socket_registered_after_its_session_was_revoked_is_closed_4401() -> None:
    """The handshake authorized the session, then sign-out revoked it and closed that session's sockets,
    and only then did this socket's registration reach the loop."""

    async def scenario(b: WebSocketBroadcaster) -> None:
        late_ws, other_ws = FakeWebSocket(), FakeWebSocket()
        late = _conn(b, late_ws, "s1")
        b.close_session("s1")
        await _settle()
        await _attach(b, late)
        assert late_ws.closed_with == 4401
        assert late_ws.sent == [], "no hello, no team data"
        assert late not in b.connections(TEAM)
        await _attach(b, _conn(b, other_ws, "s2"))  # positive control: another session registers
        assert other_ws.sent == [HELLO] and other_ws.closed_with is None

    _run(scenario)


def test_API_26b_revoked_sessions_are_forgotten_after_the_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(broadcast, "REVOKED_TTL_S", 0.05)

    async def scenario(b: WebSocketBroadcaster) -> None:
        b.close_session("s1")
        await _settle()
        assert b.revoked_count() == 1
        await asyncio.sleep(0.1)
        b.close_session("s2")  # any later revocation prunes the expired ones
        await _settle()
        assert b.revoked_count() == 1

    _run(scenario)


def test_API_24_socket_authorized_before_a_reset_but_registered_after_it_is_closed_4401() -> None:
    async def scenario(b: WebSocketBroadcaster) -> None:
        old_ws, new_ws = FakeWebSocket(), FakeWebSocket()
        before_reset = _conn(b, old_ws, "s1")
        b.reset()
        await _settle()
        await _attach(b, before_reset)
        assert old_ws.closed_with == 4401
        assert old_ws.sent == []
        assert before_reset not in b.connections(TEAM)
        await _attach(b, _conn(b, new_ws, "s9"))  # built after the reset: registers normally
        assert new_ws.sent == [HELLO] and new_ws.closed_with is None

    _run(scenario)


def test_API_22_sockets_per_session_are_capped() -> None:
    async def scenario(b: WebSocketBroadcaster) -> None:
        cap = broadcast.MAX_SOCKETS_PER_SESSION
        assert cap == 8
        open_ws = [FakeWebSocket() for _ in range(cap)]
        conns = [_conn(b, ws, "s1", TEAM if k % 2 else "team_sales") for k, ws in enumerate(open_ws)]
        for c in conns:
            await _attach(b, c)
        assert all(ws.closed_with is None for ws in open_ws)

        extra_ws = FakeWebSocket()
        extra = _conn(b, extra_ws, "s1")
        await _attach(b, extra)
        assert extra_ws.closed_with == broadcast.CLOSE_TOO_MANY == 4429
        assert extra_ws.sent == []
        assert extra not in b.connections(TEAM)

        other_ws = FakeWebSocket()
        await _attach(b, _conn(b, other_ws, "s2"))  # the cap is per session
        assert other_ws.closed_with is None

        b.detach(conns[0])  # one of s1's sockets goes away: there is room again
        await _settle()
        again_ws = FakeWebSocket()
        await _attach(b, _conn(b, again_ws, "s1"))
        assert again_ws.closed_with is None and again_ws.sent == [HELLO]

        # A socket closed for being slow (1013) but not detached yet does not hold a place.
        conns[1].close(broadcast.CLOSE_TRY_AGAIN)
        await _settle()
        last_ws = FakeWebSocket()
        await _attach(b, _conn(b, last_ws, "s1"))
        assert last_ws.closed_with is None and last_ws.sent == [HELLO]

    _run(scenario)
