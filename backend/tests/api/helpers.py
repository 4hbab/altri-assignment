"""Helpers for the black-box API tests (docs/contracts.md sections 1, 4 and 6).

Plain functions live here so test modules can import them; fixtures live in conftest.py.
The shared harness (backend/tests/conftest.py) and the independent oracle
(tests/oracle/expected_report.py) are loaded by file path, so this works whatever
pytest's import mode is and whichever other conftest.py files exist.
Expected values are derived from seed.json or from the oracle, never from the app.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import re
import socket
import struct
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import psycopg
import pytest
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import ClientConnection, connect

TESTS_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = TESTS_DIR.parent
REPO_ROOT = BACKEND_DIR.parent


def _load(name: str, path: Path) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


harness = _load("l10_api_shared_harness", TESTS_DIR / "conftest.py")
oracle = _load("l10_api_oracle", REPO_ROOT / "tests" / "oracle" / "expected_report.py")

API_URL: str = harness.API_URL
WEB_ORIGIN: str = harness.WEB_ORIGIN
DATABASE_URL: str = harness.DATABASE_URL
SEED: dict[str, Any] = harness.SEED
SEED_NOW: str = harness.SEED_NOW
error_code = harness.error_code
reset_stack = harness.reset_stack
set_clock = harness.set_clock
advance_clock = harness.advance_clock
http_client = harness.http_client
login = harness.login

ADMIN: str = harness.ADMIN
TM_LEAD: str = harness.TM_LEAD
TM_LEAD_2: str = harness.TM_LEAD_2
TM_LEAD_3: str = harness.TM_LEAD_3
OBS_LEAD: str = harness.OBS_LEAD
TM_SALES: str = harness.TM_SALES
OBS_SALES: str = harness.OBS_SALES
TM_OPS: str = harness.TM_OPS

LEAD, SALES, OPS = "team_lead", "team_sales", "team_ops"
MISSING_TEAM = "team_does_not_exist"
FOREIGN_ORIGIN = "http://localhost:4444"  # same site as the web origin (every localhost port), other origin
OVERSIZED = json.dumps({"title": "x" * (70 * 1024)})  # over the API's and the proxy's body limit

AsUser = Callable[[str], httpx.Client]  # the `as_user` fixture: sign in as a user id, get a client

# ---------------------------------------------------------------------------
# Seed-derived expectations
# ---------------------------------------------------------------------------
USERS = {u["id"]: u for u in SEED["users"]}
MEASURABLES = {m["id"]: m for m in SEED["measurables"]}
ISSUES = {i["id"]: i for i in SEED["issues"]}
TODOS = {t["id"]: t for t in SEED["todos"]}
ROCKS = {r["id"]: r for r in SEED["rocks"]}
MEETINGS = {m["id"]: m for m in SEED["meetings"]}

CURRENT_WEEK = "2026-11-09"
LAST_CLOSED_WEEK = "2026-11-02"
WINDOW = [(date(2026, 8, 17) + timedelta(weeks=k)).isoformat() for k in range(13)]  # Aug 17 .. Nov 9
assert WINDOW[-1] == CURRENT_WEEK

AGENDA = [
    {"section": "scorecard", "title": "Scorecard", "minutes": 5},
    {"section": "ids", "title": "IDS", "minutes": 60},
    {"section": "conclude", "title": "Conclude", "minutes": 10},
]
SECTION_LIMITS = {"scorecard": 300, "ids": 3600, "conclude": 600}

ISSUE_KEYS = (
    "id",
    "team_id",
    "title",
    "owner",
    "priority",
    "created_at",
    "solved_at",
    "resolution_note",
    "source",
)
TODO_KEYS = (
    "id",
    "team_id",
    "title",
    "owner",
    "due_date",
    "done_at",
    "created_at",
    "overdue",
    "source_issue",
)
MEETING_STATE_KEYS = (
    "id",
    "team_id",
    "status",
    "facilitator",
    "started_at",
    "ended_at",
    "section",
    "section_started_at",
    "section_limit_seconds",
    "section_elapsed_seconds",
    "over_time",
    "server_now",
    "agenda",
    "attendees",
    "ratings",
    "average_rating",
    "scorecard_week",
    "issues_solved",
    "todos_created",
)
SUMMARY_KEYS = (
    "meeting_id",
    "team_id",
    "started_at",
    "ended_at",
    "scorecard_week",
    "measurable_status",
    "issues_solved",
    "todos_created",
    "attendee_ids",
    "rating",
    "measurables",
    "issues",
    "todos",
    "attendees",
)


def user_ref(user_id: str) -> dict[str, str]:
    return {"id": user_id, "name": USERS[user_id]["name"]}


def oracle_at(now: str = SEED_NOW) -> Any:
    return oracle.Oracle(SEED, oracle.parse_ts(now))


def oracle_report(now: str = SEED_NOW) -> dict[str, Any]:
    return dict(oracle.compute(SEED, oracle.parse_ts(now)))


def half_up(value: Decimal, places: str) -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def expected_average(ratings: list[int]) -> float | None:
    if not ratings:
        return None
    return float(half_up(Decimal(sum(ratings)) / Decimal(len(ratings)), "0.1"))


def expected_issue(issue_id: str) -> dict[str, Any]:
    i = ISSUES[issue_id]
    src = i["source"]
    return {
        "id": issue_id,
        "team_id": i["team_id"],
        "title": i["title"],
        "owner": user_ref(i["owner_id"]),
        "priority": i["priority"],
        "created_at": i["created_at"],
        "solved_at": i["solved_at"],
        "resolution_note": i["resolution_note"],
        "source": None
        if src is None
        else {
            "measurable_id": src["measurable_id"],
            "measurable_name": MEASURABLES[src["measurable_id"]]["name"],
            "week_start": src["week_start"],
        },
    }


def expected_todo(todo_id: str, now: str = SEED_NOW) -> dict[str, Any]:
    t = TODOS[todo_id]
    overdue_ids = oracle_at(now).overdue_todos(t["team_id"])
    src = t["source_issue_id"]
    return {
        "id": todo_id,
        "team_id": t["team_id"],
        "title": t["title"],
        "owner": user_ref(t["owner_id"]),
        "due_date": t["due_date"],
        "done_at": t["done_at"],
        "created_at": t["created_at"],
        "overdue": todo_id in overdue_ids,
        "source_issue": None if src is None else {"id": src, "title": ISSUES[src]["title"]},
    }


def seed_todo_order(team_id: str) -> list[str]:
    """Contract: To-Dos sorted by due_date, then created_at, then id."""
    todos = [t for t in SEED["todos"] if t["team_id"] == team_id]
    todos.sort(key=lambda t: (t["due_date"], oracle.parse_ts(t["created_at"]), t["id"]))
    return [t["id"] for t in todos]


def seed_score(measurable_id: str, week: str) -> float | None:
    for s in SEED["scores"]:
        if s["measurable_id"] == measurable_id and s["week_start"] == week:
            return float(s["value"])
    return None


def pick(d: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    missing = [k for k in keys if k not in d]
    assert not missing, f"missing keys {missing} in {d}"
    return {k: d[k] for k in keys}


# ---------------------------------------------------------------------------
# Timestamps and the server clock
# ---------------------------------------------------------------------------
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def ts(value: Any) -> datetime:
    """Parse a contract timestamp (ISO 8601 UTC, Z suffix, second precision)."""
    assert isinstance(value, str) and TS_RE.match(value), f"not a contract timestamp: {value!r}"
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def fmt(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


SERVER_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def server_ts(value: Any) -> datetime:
    """Parse a server clock reading: `server_now` (MeetingState, hello, time_sync) and `GET /api/clock`
    use millisecond precision, `2026-11-11T15:00:00.123Z` (contracts.md section 1)."""
    assert isinstance(value, str) and SERVER_TS_RE.match(value), (
        f"not a millisecond-precision server timestamp: {value!r}"
    )
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


def server_now() -> datetime:
    with http_client() as c:
        r = c.get("/api/clock")
        assert r.status_code == 200, r.text
        return server_ts(r.json()["now"])


SLACK = timedelta(seconds=1)  # second-precision timestamps may be truncated or rounded


def assert_between(value: Any, lo: datetime, hi: datetime, parse: Callable[[Any], datetime] = ts) -> datetime:
    t = parse(value)
    assert lo - SLACK <= t <= hi + SLACK, f"{value} not within [{fmt(lo)}, {fmt(hi)}]"
    return t


def is_number(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool)


# ---------------------------------------------------------------------------
# Error envelope
# ---------------------------------------------------------------------------
def assert_error(r: httpx.Response, status: int, code: str) -> dict[str, Any]:
    assert r.status_code == status, f"expected {status} {code}, got {r.status_code}: {r.text}"
    assert error_code(r) == code, r.text
    body: dict[str, Any] = r.json()
    if code == "validation_error":
        details = body["error"]["details"]
        assert isinstance(details, list) and details, f"422 details must list the fields: {body}"
        for d in details:
            assert {"field", "message"} <= set(d), d
    return body


# ---------------------------------------------------------------------------
# Snapshots: "database unchanged" is checked by re-reading through an authorized client
# ---------------------------------------------------------------------------
VOLATILE_KEYS = {"server_now", "section_elapsed_seconds", "over_time"}


def strip_volatile(x: Any) -> Any:
    if isinstance(x, dict):
        return {k: strip_volatile(v) for k, v in x.items() if k not in VOLATILE_KEYS}
    if isinstance(x, list):
        return [strip_volatile(v) for v in x]
    return x


def get_ok(client: httpx.Client, path: str) -> Any:
    r = client.get(path)
    assert r.status_code == 200, f"GET {path}: {r.status_code} {r.text}"
    return r.json()


# ---------------------------------------------------------------------------
# Scores
# ---------------------------------------------------------------------------
SCORE_PATH = f"/api/teams/{LEAD}/measurables/m1/scores/{CURRENT_WEEK}"


def score_cell(client: httpx.Client, measurable: str, week: str) -> dict[str, Any]:
    """One Leadership scorecard cell, as the scorecard endpoint shows it."""
    sc = get_ok(client, f"/api/teams/{LEAD}/scorecard")
    row = [m for m in sc["measurables"] if m["id"] == measurable][0]
    return dict([c for c in row["cells"] if c["week_start"] == week][0])


def stored_score(measurable_id: str, week: str) -> str | None:
    """The stored score as Postgres prints the NUMERIC (exact, 4 places), or None when no row exists."""
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            "SELECT value::text FROM scores WHERE measurable_id = %s AND week_start = %s",
            (measurable_id, week),
        ).fetchone()
    return None if row is None else str(row[0])


def team_snapshot(client: httpx.Client, team_id: str, extra_paths: tuple[str, ...] = ()) -> dict[str, Any]:
    base = f"/api/teams/{team_id}"
    paths = (
        base,
        f"{base}/scorecard",
        f"{base}/issues?status=unsolved",
        f"{base}/issues?status=solved",
        f"{base}/todos",
        f"{base}/rocks",
        f"{base}/meetings/active",
        f"{base}/meetings/last-summary",
        *extra_paths,
    )
    return {p: strip_volatile(get_ok(client, p)) for p in paths}


LEAD_MEETING_PATHS = (
    "/api/teams/team_lead/meetings/mt1",
    "/api/teams/team_lead/meetings/mt1/summary",
    "/api/teams/team_lead/meetings/mt2/summary",
)


# ---------------------------------------------------------------------------
# Endpoint table (contracts.md section 4, team-scoped routes)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Endpoint:
    name: str
    method: str
    path: str  # placeholders: {t} team, {m} measurable, {w} week, {i} issue, {td} todo, {mt} meeting
    body: dict[str, Any] | None = None
    write: bool = False

    @property
    def has_subresource(self) -> bool:
        return any(p in self.path for p in ("{m}", "{i}", "{td}", "{mt}"))

    def url(self, ids: dict[str, str]) -> str:
        return self.path.format(**ids)

    def payload(self, ids: dict[str, str]) -> dict[str, Any] | None:
        if self.body is None:
            return None
        return {k: (v.format(**ids) if isinstance(v, str) and "{" in v else v) for k, v in self.body.items()}

    def call(self, client: httpx.Client, ids: dict[str, str]) -> httpx.Response:
        body = self.payload(ids)
        if body is None:
            return client.request(self.method, self.url(ids))
        return client.request(self.method, self.url(ids), json=body)


T = "/api/teams/{t}"
TEAM_ENDPOINTS: list[Endpoint] = [
    Endpoint("team_detail", "GET", T),
    Endpoint("scorecard", "GET", T + "/scorecard"),
    Endpoint("score_put", "PUT", T + "/measurables/{m}/scores/{w}", {"value": 11}, write=True),
    Endpoint("make_issue", "POST", T + "/measurables/{m}/scores/{w}/issue", write=True),
    Endpoint("issues_unsolved", "GET", T + "/issues"),
    Endpoint("issues_solved", "GET", T + "/issues?status=solved"),
    Endpoint("issue_create", "POST", T + "/issues", {"title": "Probe issue", "priority": 2}, write=True),
    Endpoint("issue_priority", "PATCH", T + "/issues/{i}", {"priority": 1}, write=True),
    Endpoint("issue_solve", "POST", T + "/issues/{i}/solve", {"note": "Probe note"}, write=True),
    Endpoint(
        "issue_add_todo",
        "POST",
        T + "/issues/{i}/todos",
        {"title": "Probe to-do", "owner_id": "{owner}"},
        write=True,
    ),
    Endpoint("todos", "GET", T + "/todos"),
    Endpoint("todo_done", "PATCH", T + "/todos/{td}", {"done": True}, write=True),
    Endpoint("rocks", "GET", T + "/rocks"),
    Endpoint("meeting_active", "GET", T + "/meetings/active"),
    Endpoint("meeting_last_summary", "GET", T + "/meetings/last-summary"),
    Endpoint("meeting_start", "POST", T + "/meetings", write=True),
    Endpoint("meeting_join", "POST", T + "/meetings/{mt}/join", write=True),
    Endpoint(
        "meeting_advance", "POST", T + "/meetings/{mt}/advance", {"from_section": "scorecard"}, write=True
    ),
    Endpoint("meeting_rating", "PUT", T + "/meetings/{mt}/rating", {"rating": 8}, write=True),
    Endpoint("meeting_end", "POST", T + "/meetings/{mt}/end", write=True),
    Endpoint("meeting_state", "GET", T + "/meetings/{mt}"),
    Endpoint("meeting_summary", "GET", T + "/meetings/{mt}/summary"),
]
ENDPOINTS_BY_NAME = {e.name: e for e in TEAM_ENDPOINTS}
SUBRESOURCE_ENDPOINTS = [e for e in TEAM_ENDPOINTS if e.has_subresource]
WRITE_ENDPOINTS = [e for e in TEAM_ENDPOINTS if e.write]

# Real Leadership ids, and ids that exist nowhere.
LEAD_IDS = {
    "t": LEAD,
    "m": "m1",
    "w": LAST_CLOSED_WEEK,
    "i": "i1",
    "td": "t12",
    "mt": "mt1",
    "owner": TM_LEAD,
}
NOWHERE_SUB_IDS = {"m": "m_nope", "i": "i_nope", "td": "t_nope", "mt": "mt_nope"}

# Identity routes that need a session (contracts.md section 4, "Session and identity").
SESSION_ENDPOINTS: list[Endpoint] = [
    Endpoint("me", "GET", "/api/me"),
    Endpoint("agenda", "GET", "/api/agenda"),
    Endpoint("teams", "GET", "/api/teams"),
    Endpoint("sign_out", "DELETE", "/api/session"),
]


# ---------------------------------------------------------------------------
# Meeting helpers (each asserts the happy-path status)
# ---------------------------------------------------------------------------
def mt_path(team_id: str, meeting_id: str, suffix: str = "") -> str:
    return f"/api/teams/{team_id}/meetings/{meeting_id}{suffix}"


def start_meeting(client: httpx.Client, team_id: str = LEAD) -> dict[str, Any]:
    r = client.post(f"/api/teams/{team_id}/meetings")
    assert r.status_code == 201, r.text
    return dict(r.json())


def join(client: httpx.Client, meeting_id: str, team_id: str = LEAD) -> dict[str, Any]:
    r = client.post(mt_path(team_id, meeting_id, "/join"))
    assert r.status_code == 200, r.text
    return dict(r.json())


def advance(client: httpx.Client, meeting_id: str, from_section: str, team_id: str = LEAD) -> dict[str, Any]:
    r = client.post(mt_path(team_id, meeting_id, "/advance"), json={"from_section": from_section})
    assert r.status_code == 200, r.text
    return dict(r.json())


def rate(client: httpx.Client, meeting_id: str, rating: int, team_id: str = LEAD) -> dict[str, Any]:
    r = client.put(mt_path(team_id, meeting_id, "/rating"), json={"rating": rating})
    assert r.status_code == 200, r.text
    return dict(r.json())


def end(client: httpx.Client, meeting_id: str, team_id: str = LEAD) -> dict[str, Any]:
    r = client.post(mt_path(team_id, meeting_id, "/end"))
    assert r.status_code == 200, r.text
    return dict(r.json())


def meeting_state(client: httpx.Client, meeting_id: str, team_id: str = LEAD) -> dict[str, Any]:
    return dict(get_ok(client, mt_path(team_id, meeting_id)))


def to_conclude(facilitator: httpx.Client, meeting_id: str, team_id: str = LEAD) -> dict[str, Any]:
    advance(facilitator, meeting_id, "scorecard", team_id)
    return advance(facilitator, meeting_id, "ids", team_id)


def assert_timer_consistent(state: dict[str, Any]) -> None:
    """section_elapsed_seconds is derived from server_now and section_started_at (MT-5)."""
    elapsed = state["section_elapsed_seconds"]
    assert isinstance(elapsed, int) and not isinstance(elapsed, bool) and elapsed >= 0, state
    derived = (server_ts(state["server_now"]) - ts(state["section_started_at"])).total_seconds()
    assert abs(elapsed - derived) <= 1, f"elapsed {elapsed} vs server_now - section_started_at {derived}"
    assert state["section_limit_seconds"] == SECTION_LIMITS[state["section"]], state
    assert state["over_time"] is (elapsed > state["section_limit_seconds"]), state


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------
def run_concurrently(
    calls: list[Callable[[], httpx.Response]], timeout: float = 30.0
) -> list[httpx.Response]:
    """Run each call on its own thread, all released together by a Barrier."""
    barrier = threading.Barrier(len(calls))
    results: list[httpx.Response | None] = [None] * len(calls)
    errors: list[BaseException] = []

    def worker(k: int) -> None:
        try:
            barrier.wait(timeout=timeout)
            results[k] = calls[k]()
        except BaseException as exc:  # noqa: BLE001 - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(k,), daemon=True) for k in range(len(calls))]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout + 30)
    assert not errors, f"concurrent calls raised: {errors!r}"
    assert all(r is not None for r in results), "a concurrent call did not finish"
    return [r for r in results if r is not None]


# ---------------------------------------------------------------------------
# Polling
# ---------------------------------------------------------------------------
def poll_until(fn: Callable[[], Any], timeout: float, interval: float = 0.5, what: str = "condition") -> Any:
    deadline = time.monotonic() + timeout
    last: Any = None
    while time.monotonic() < deadline:
        try:
            last = fn()
        except (httpx.HTTPError, OSError) as exc:
            last = exc
        else:
            if last:
                return last
        time.sleep(interval)
    pytest.fail(f"timed out after {timeout}s waiting for {what}; last result: {last!r}")


# ---------------------------------------------------------------------------
# WebSockets
# ---------------------------------------------------------------------------
def ws_url(team_id: str) -> str:
    base = API_URL.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return f"{base}/api/teams/{team_id}/ws"


def ws_headers(client: httpx.Client | None, origin: str | None = WEB_ORIGIN) -> dict[str, str]:
    headers: dict[str, str] = {}
    if client is not None:
        cookie = client.cookies.get("l10_session")
        assert cookie, "client has no l10_session cookie"
        headers["Cookie"] = f"l10_session={cookie}"
    if origin is not None:
        headers["Origin"] = origin
    return headers


def ws_connect(team_id: str, headers: dict[str, str]) -> ClientConnection:
    try:
        conn = connect(ws_url(team_id), additional_headers=headers, open_timeout=5, close_timeout=2)
    except InvalidStatus as exc:
        pytest.fail(
            f"WS handshake answered HTTP {exc.response.status_code}; the contract requires an accepted "
            "socket closed with a 44xx code"
        )
    # Enter the context so websockets>=17.1 treats this as managed use; the caller (or SocketPool) closes it.
    return conn.__enter__()


def ws_recv_json(ws: ClientConnection, timeout: float) -> dict[str, Any]:
    raw = ws.recv(timeout=timeout)
    msg = json.loads(raw)
    assert isinstance(msg, dict) and "type" in msg, f"not a typed message: {raw!r}"
    return msg


def ws_expect_close(team_id: str, headers: dict[str, str], timeout: float = 3.0) -> int | None:
    """Connect and return the close code. Fails if any data message arrives first (no leak)."""
    ws = ws_connect(team_id, headers)
    try:
        raw = ws.recv(timeout=timeout)
    except ConnectionClosed as exc:
        return exc.rcvd.code if exc.rcvd is not None else None
    except TimeoutError:
        pytest.fail(f"socket to {team_id} stayed open; expected it to be closed")
    finally:
        ws.close()
    pytest.fail(f"expected the socket to {team_id} to close, but received {raw!r}")


def ws_close_code(ws: ClientConnection, timeout: float = 3.0) -> int | None:
    """Read an open socket until the server closes it and return the close code (messages are skipped)."""
    try:
        while True:
            ws_recv_json(ws, timeout=timeout)
    except ConnectionClosed as exc:
        return exc.rcvd.code if exc.rcvd is not None else None
    except TimeoutError:
        pytest.fail("the socket stayed open")


def ws_open(
    team_id: str, client: httpx.Client, origin: str | None = WEB_ORIGIN
) -> tuple[ClientConnection, dict]:
    """Open an authorized socket and return it with its hello snapshot."""
    ws = ws_connect(team_id, ws_headers(client, origin))
    try:
        hello = ws_recv_json(ws, timeout=3)
    except ConnectionClosed as exc:
        pytest.fail(f"authorized socket to {team_id} was closed: {exc}")
    assert hello["type"] == "hello", hello
    return ws, hello


def ws_wait_for(
    ws: ClientConnection, pred: Callable[[dict[str, Any]], bool], timeout: float, what: str
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    seen: list[dict[str, Any]] = []
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            msg = ws_recv_json(ws, timeout=remaining)
        except TimeoutError:
            break
        seen.append(msg)
        if pred(msg):
            return msg
    pytest.fail(f"no {what} within {timeout}s; received {seen}")


def ws_assert_silent(
    ws: ClientConnection, pred: Callable[[dict[str, Any]], bool], duration: float, what: str
) -> None:
    deadline = time.monotonic() + duration
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        try:
            msg = ws_recv_json(ws, timeout=remaining)
        except TimeoutError:
            return
        assert not pred(msg), f"unexpected {what}: {msg}"


def ws_drain(ws: ClientConnection, quiet: float = 0.3) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    while True:
        try:
            out.append(ws_recv_json(ws, timeout=quiet))
        except TimeoutError:
            return out


def ws_kill_transport(ws: ClientConnection) -> None:
    """Drop a socket the way a dead network does: no close frame, the TCP connection is reset (RST)."""
    sock = ws.socket
    with contextlib.suppress(OSError):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    # shutdown() (unlike close()) acts on the connection itself, so the client's blocked reader thread
    # wakes up on EOF instead of keeping the socket alive; it can no longer send a close frame.
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)
    with contextlib.suppress(OSError):
        sock.close()


def raw_request(client: httpx.Client, method: str, path: str, body: str) -> httpx.Response:
    """Send a JSON body exactly as written (e.g. `NaN`, `1e13`), bypassing httpx's own JSON encoder."""
    return client.request(method, path, content=body.encode(), headers={"Content-Type": "application/json"})


def is_team_event(msg: dict[str, Any]) -> bool:
    return msg.get("type") in ("meeting", "invalidate")


@dataclass
class SocketPool:
    """Tracks sockets opened by a test so they are always closed."""

    sockets: list[ClientConnection] = field(default_factory=list)

    def open(self, team_id: str, client: httpx.Client) -> tuple[ClientConnection, dict]:
        ws, hello = ws_open(team_id, client)
        self.sockets.append(ws)
        return ws, hello

    def close_all(self) -> None:
        for ws in self.sockets:
            with contextlib.suppress(Exception):  # best effort teardown
                ws.close()
