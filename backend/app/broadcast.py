"""Real-time fan-out to the team WebSockets (contracts.md section 4, "Real-time"; MT-6, MT-7, INT-4).

Shape:
- One in-process registry, `team_id -> set of Connection`, owned by the event loop: it is only touched by
  callbacks that run on the loop thread, so it needs no lock.
- Route handlers are sync `def`s running in FastAPI's threadpool. They call the broadcaster AFTER their
  transaction commits; every call serializes the message once and hands it to the loop with
  `loop.call_soon_threadsafe`, so a route never blocks on a socket. Callbacks run in FIFO order.
- Each Connection has its own bounded queue and its own sender task. Fan-out only does `put_nowait`, so a
  dead or slow socket can only stall its own sender (API-49c). A send that fails or takes longer than
  SEND_TIMEOUT_S, or a queue that overflows, closes that one connection; the client reconnects and gets a
  fresh `hello` snapshot (MT-7).
- `ordered(team_id)`: a per-team lock (a threading.Lock) held while a `meeting` snapshot is READ and
  scheduled. Two concurrent meeting changes therefore reach the loop in the order their states were read,
  so the last message a client receives is never older than the last commit. The `hello` snapshot of a new
  socket is read and queued under the same lock, so nothing it already contains arrives after it as stale.
- Registration races. A socket is authorized (session and team read from the database, in the threadpool)
  before its registration reaches the loop, so a sign-out or a test reset can land in between. The loop
  therefore remembers revoked session ids for REVOKED_TTL_S (far longer than any handshake) and counts
  resets (`generation`, read on the loop BEFORE the handshake authorizes): a registration whose session was
  revoked, or whose handshake began before the last reset, is closed 4401 instead of receiving team data.
- At most MAX_SOCKETS_PER_SESSION registered sockets per session (a browser needs one per open tab); the
  next one is closed 4429, so one session cannot pile up sockets and queues in the process.
- Single API process: the registry lives in memory, so the stack runs one uvicorn worker. More workers (or
  hosts) would need a shared bus, e.g. Postgres LISTEN/NOTIFY, fanning out to each process's registry.

Before `bind` (e.g. an app built in-process without its lifespan) every call is a no-op.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, nullcontext
from datetime import datetime
from typing import Any, Protocol

from starlette.websockets import WebSocket

from .clock import format_ts_ms

log = logging.getLogger(__name__)

QUEUE_SIZE = 100  # messages buffered per socket before it counts as too slow and is closed
SEND_TIMEOUT_S = 10.0
CLOSE_TIMEOUT_S = 2.0
REVOKED_TTL_S = 60.0  # how long a revoked session id is remembered (covers a handshake in flight)
MAX_SOCKETS_PER_SESSION = 8

# Close codes (contracts.md section 4): 4401 no valid session, 4403 foreign Origin, 4404 team not accessible,
# 4429 too many sockets for this session.
CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN_ORIGIN = 4403
CLOSE_NOT_FOUND = 4404
CLOSE_TOO_MANY = 4429
CLOSE_TRY_AGAIN = 1013  # too slow to keep up: reconnect and resnapshot


class Broadcaster(Protocol):
    def ordered(self, team_id: str) -> AbstractContextManager[object]:
        """Hold while reading a meeting snapshot and scheduling it (see the module docstring)."""

    def invalidate(self, team_id: str, resources: Iterable[str]) -> None:
        """A committed data change in the team: send {"type":"invalidate","resources":[...]}, resources
        from "scorecard" | "issues" | "todos" | "rocks"."""

    def meeting(self, team_id: str, state: dict[str, Any]) -> None:
        """A committed change of the team's meeting: send {"type":"meeting","meeting": state}."""

    def time_sync(self, server_now: datetime) -> None:
        """The test clock moved: send {"type":"time_sync","server_now"} to every open socket."""

    def reset(self) -> None:
        """The test reset reloaded every table and cleared sessions: close every socket (4401)."""

    def close_session(self, session_id: str) -> None:
        """A session was revoked (sign-out): close its sockets (4401)."""


class NullBroadcaster:
    def ordered(self, team_id: str) -> AbstractContextManager[object]:
        return nullcontext()

    def invalidate(self, team_id: str, resources: Iterable[str]) -> None:
        return None

    def meeting(self, team_id: str, state: dict[str, Any]) -> None:
        return None

    def time_sync(self, server_now: datetime) -> None:
        return None

    def reset(self) -> None:
        return None

    def close_session(self, session_id: str) -> None:
        return None


def encode(message: dict[str, Any]) -> str:
    return json.dumps(message, separators=(",", ":"))


class Connection:
    """One accepted team socket. Only the event loop thread touches it. `generation` is the broadcaster's
    reset count read before the handshake authorized the socket (see the module docstring)."""

    def __init__(self, websocket: WebSocket, team_id: str, session_id: str, generation: int) -> None:
        self.websocket = websocket
        self.team_id = team_id
        self.session_id = session_id
        self.generation = generation
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self.closed = False
        self._sender: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._sender = asyncio.get_running_loop().create_task(self._send_loop())

    def offer(self, text: str) -> None:
        """Queue a message without ever waiting; a full queue closes this connection."""
        if self.closed:
            return
        try:
            self.queue.put_nowait(text)
        except asyncio.QueueFull:
            log.info("closing a socket of team %s: %d messages behind", self.team_id, QUEUE_SIZE)
            self.close(CLOSE_TRY_AGAIN)

    async def _send_loop(self) -> None:
        while True:
            text = await self.queue.get()
            try:
                await asyncio.wait_for(self.websocket.send_text(text), SEND_TIMEOUT_S)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - any failed write means this socket is gone
                self.close(CLOSE_TRY_AGAIN)
                return

    def close(self, code: int) -> None:
        if self.closed:
            return
        self.closed = True
        if self._sender is not None and self._sender is not asyncio.current_task():
            self._sender.cancel()
        asyncio.get_running_loop().create_task(self._close_socket(code))

    async def _close_socket(self, code: int) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self.websocket.close(code), CLOSE_TIMEOUT_S)


class WebSocketBroadcaster:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._teams: dict[str, set[Connection]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        # Loop-owned, like _teams: resets so far, and revoked session id -> loop.time() of the revocation.
        self._generation = 0
        self._revoked: dict[str, float] = {}

    # -- lifecycle (called on the loop) ---------------------------------------------------------------

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def shutdown(self) -> None:
        self._close_all(1001)
        self._loop = None

    @property
    def generation(self) -> int:
        """The number of resets so far. Read on the loop, before a handshake authorizes its socket."""
        return self._generation

    def connections(self, team_id: str) -> frozenset[Connection]:
        """The team's registered sockets (on the loop; for tests and diagnostics)."""
        return frozenset(self._teams.get(team_id, ()))

    def revoked_count(self) -> int:
        """How many revoked session ids are remembered (on the loop; for tests and diagnostics)."""
        return len(self._revoked)

    # -- thread side ----------------------------------------------------------------------------------

    @contextlib.contextmanager
    def ordered(self, team_id: str) -> Iterator[None]:
        with self._locks_guard:
            lock = self._locks.setdefault(team_id, threading.Lock())
        with lock:
            yield

    def _schedule(self, callback: Callable[..., None], *args: Any) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        with contextlib.suppress(RuntimeError):  # the loop closed between the check and the call
            loop.call_soon_threadsafe(callback, *args)

    def invalidate(self, team_id: str, resources: Iterable[str]) -> None:
        self._schedule(self._fan_out, team_id, encode({"type": "invalidate", "resources": list(resources)}))

    def meeting(self, team_id: str, state: dict[str, Any]) -> None:
        self._schedule(self._fan_out, team_id, encode({"type": "meeting", "meeting": state}))

    def time_sync(self, server_now: datetime) -> None:
        self._schedule(
            self._fan_out_all, encode({"type": "time_sync", "server_now": format_ts_ms(server_now)})
        )

    def reset(self) -> None:
        self._schedule(self._reset)

    def close_session(self, session_id: str) -> None:
        self._schedule(self._close_session, session_id)

    def attach(self, conn: Connection, hello: dict[str, Any]) -> None:
        """Register `conn` with `hello` as its first message. Call while holding `ordered(team)`, with
        `hello` read under that same lock, from a worker thread (the registration runs on the loop, in
        order with every message scheduled before and after it)."""
        self._schedule(self._register, conn, encode(hello))

    # -- loop side ------------------------------------------------------------------------------------

    def _register(self, conn: Connection, hello: str) -> None:
        if conn.closed:
            return
        self._prune_revoked()
        if conn.session_id in self._revoked or conn.generation != self._generation:
            # Signed out, or reset, after this socket's handshake read its session: it is not authorized.
            conn.close(CLOSE_UNAUTHENTICATED)
            return
        same_session = sum(  # sockets already closed (e.g. 1013) but not yet detached do not count
            1
            for peers in self._teams.values()
            for c in peers
            if c.session_id == conn.session_id and not c.closed
        )
        if same_session >= MAX_SOCKETS_PER_SESSION:
            log.info("refusing a socket of team %s: %d open for its session", conn.team_id, same_session)
            conn.close(CLOSE_TOO_MANY)
            return
        conn.offer(hello)
        conn.start()
        self._teams.setdefault(conn.team_id, set()).add(conn)

    def detach(self, conn: Connection) -> None:
        """On the loop, when the socket's receive loop ends."""
        peers = self._teams.get(conn.team_id)
        if peers is not None:
            peers.discard(conn)
            if not peers:
                del self._teams[conn.team_id]
        conn.close(1000)

    def _fan_out(self, team_id: str, text: str) -> None:
        for conn in list(self._teams.get(team_id, ())):
            conn.offer(text)

    def _fan_out_all(self, text: str) -> None:
        for peers in list(self._teams.values()):
            for conn in list(peers):
                conn.offer(text)

    def _close_all(self, code: int) -> None:
        for team_id, peers in list(self._teams.items()):
            for conn in list(peers):
                conn.close(code)
            self._teams.pop(team_id, None)

    def _reset(self) -> None:
        self._generation += 1
        self._close_all(CLOSE_UNAUTHENTICATED)

    def _prune_revoked(self) -> None:
        if not self._revoked:
            return
        cutoff = asyncio.get_running_loop().time() - REVOKED_TTL_S
        for session_id, revoked_at in list(self._revoked.items()):
            if revoked_at < cutoff:
                del self._revoked[session_id]

    def _close_session(self, session_id: str) -> None:
        self._prune_revoked()
        self._revoked[session_id] = asyncio.get_running_loop().time()
        for peers in list(self._teams.values()):
            for conn in list(peers):
                if conn.session_id == session_id:
                    peers.discard(conn)
                    conn.close(CLOSE_UNAUTHENTICATED)
