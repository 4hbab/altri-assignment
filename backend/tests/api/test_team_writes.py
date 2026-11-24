"""Team-page write details not covered by the planned cases.

INT-16  marking an already-done To-Do done again keeps its done_at; undo then redo stamps the new time.
INT-1   an Issue solved, or a To-Do created, while the team has an active meeting stores that meeting's id
        (solved_in_meeting_id / created_in_meeting_id) in the same transaction; with no active meeting,
        or for another team's meeting, nothing is linked. The active meeting is inserted with SQL here, so
        this holds independently of the meeting routes.
"""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import psycopg
import pytest

from .helpers import DATABASE_URL, TM_LEAD, TM_LEAD_2, TM_SALES, AsUser, advance_clock, get_ok

pytestmark = pytest.mark.api


def _todo(client: httpx.Client, todo_id: str) -> dict:
    return [t for t in get_ok(client, "/api/teams/team_lead/todos")["todos"] if t["id"] == todo_id][0]


def test_INT_16_done_again_keeps_done_at(as_user: AsUser) -> None:
    blake = as_user(TM_LEAD_2)
    seeded = _todo(blake, "t20")["done_at"]
    assert seeded == "2026-11-03T20:00:00Z"
    advance_clock(60)
    r = blake.patch("/api/teams/team_lead/todos/t20", json={"done": True})
    assert r.status_code == 200, r.text
    assert r.json()["done_at"] == seeded, "a repeated done keeps the original completion time"
    assert get_ok(blake, "/api/teams/team_lead/todos")["completion"]["done"] == 9

    first = blake.patch("/api/teams/team_lead/todos/t31", json={"done": True}).json()["done_at"]
    advance_clock(120)
    assert blake.patch("/api/teams/team_lead/todos/t31", json={"done": True}).json()["done_at"] == first
    assert blake.patch("/api/teams/team_lead/todos/t31", json={"done": False}).json()["done_at"] is None
    redone = blake.patch("/api/teams/team_lead/todos/t31", json={"done": True}).json()["done_at"]
    assert redone > first, "after an undo, done stamps the new server time"


@pytest.fixture
def sql() -> Iterator[psycopg.Connection]:
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        yield conn


INSERT_ACTIVE_MEETING = """
    INSERT INTO meetings (id, team_id, facilitator_id, started_at, ended_at, section, section_started_at)
    VALUES (%s, %s, %s, '2026-11-11T14:50:00Z', NULL, 'ids', '2026-11-11T14:55:00Z')
"""


def _insert_active_meeting(sql: psycopg.Connection, meeting_id: str, team_id: str, facilitator: str) -> None:
    sql.execute(INSERT_ACTIVE_MEETING, (meeting_id, team_id, facilitator))


def test_INT_1_solve_and_add_todo_link_the_active_meeting(as_user: AsUser, sql: psycopg.Connection) -> None:
    _insert_active_meeting(sql, "mt_live_probe", "team_lead", TM_LEAD)
    _insert_active_meeting(sql, "mt_sales_probe", "team_sales", TM_SALES)  # another team's: never linked
    casey = as_user(TM_LEAD)
    assert (
        casey.post("/api/teams/team_lead/issues/i1/solve", json={"note": "In the meeting"}).status_code == 200
    )
    todo = casey.post(
        "/api/teams/team_lead/issues/i1/todos", json={"title": "Follow up", "owner_id": TM_LEAD}
    )
    assert todo.status_code == 201, todo.text

    issue_link = sql.execute("SELECT solved_in_meeting_id FROM issues WHERE id = 'i1'").fetchone()
    todo_link = sql.execute(
        "SELECT created_in_meeting_id FROM todos WHERE id = %s", (todo.json()["id"],)
    ).fetchone()
    assert issue_link == ("mt_live_probe",)
    assert todo_link == ("mt_live_probe",)


def test_INT_1_no_active_meeting_links_nothing(as_user: AsUser, sql: psycopg.Connection) -> None:
    _insert_active_meeting(sql, "mt_sales_probe", "team_sales", TM_SALES)
    casey = as_user(TM_LEAD)
    assert casey.post("/api/teams/team_lead/issues/i3/solve", json={"note": "Outside"}).status_code == 200
    todo = casey.post("/api/teams/team_lead/issues/i3/todos", json={"title": "Later", "owner_id": TM_LEAD})
    assert todo.status_code == 201, todo.text
    assert sql.execute("SELECT solved_in_meeting_id FROM issues WHERE id = 'i3'").fetchone() == (None,)
    row = sql.execute(
        "SELECT created_in_meeting_id FROM todos WHERE id = %s", (todo.json()["id"],)
    ).fetchone()
    assert row == (None,)


def test_IS_4_priority_of_a_solved_issue_is_refused(as_user: AsUser) -> None:
    """IS-4: a solved Issue left the ordered list; its priority is history (409), unlike an open one."""
    casey = as_user(TM_LEAD)
    r = casey.patch("/api/teams/team_lead/issues/i6", json={"priority": 5})  # solved in the seed (mt2)
    assert r.status_code == 409 and r.json()["error"]["code"] == "conflict", r.text
    solved = get_ok(casey, "/api/teams/team_lead/issues?status=solved")
    assert [i["priority"] for i in solved if i["id"] == "i6"] == [2], "unchanged"
    assert casey.patch("/api/teams/team_lead/issues/i4", json={"priority": 5}).status_code == 200  # control
