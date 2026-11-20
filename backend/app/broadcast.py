"""Real-time broadcast hook (contracts.md section 4, "Real-time").

`app.state.broadcaster` is the one object route code calls, always AFTER its transaction commits. Until the
WebSocket slice lands it is a no-op; the real implementation replaces it in create_app. Calls come from
threadpool route handlers, so implementations must not block: they hand the message to the event loop.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Protocol


class Broadcaster(Protocol):
    def invalidate(self, team_id: str, resources: Iterable[str]) -> None:
        """A committed data change in the team: send {"type":"invalidate","resources":[...]}, resources
        from "scorecard" | "issues" | "todos" | "rocks"."""

    def time_sync(self, server_now: datetime) -> None:
        """The test clock moved: send {"type":"time_sync","server_now"} to every open socket."""

    def reset(self) -> None:
        """The test reset reloaded every table (and cleared sessions)."""


class NullBroadcaster:
    def invalidate(self, team_id: str, resources: Iterable[str]) -> None:
        return None

    def time_sync(self, server_now: datetime) -> None:
        return None

    def reset(self) -> None:
        return None
