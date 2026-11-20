"""Read models: database rows -> the contract's response shapes (contracts.md section 4).

Every computed value here comes from the shared rules (app/domain/rules.py) applied to the as-of-now fact
rows of app/queries.py, the same functions the rules report uses: cell status (RULE-1), completion
(RULE-2, via app/summaries.py), overdue (RULE-3), Rock status and progress (RULE-4, RULE-5), Issue order
(RULE-6, INT-7). Nothing is recomputed in a route, and the frontend only displays these values.

`now` is always the application clock's reading (app.clock.now, INT-4), taken once per request by the
caller. The Issue and To-Do builders are also what the meeting state (step 6) embeds in `issues_solved` and
`todos_created`, so a record has one JSON shape everywhere.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from ..clock import format_ts
from ..domain.rules import Goal, is_overdue, issue_order, measurable_status, rock_progress, rock_status
from ..domain.time import current_week, last_closed_week, quarter_of, scorecard_weeks, today
from ..errors import not_found
from ..queries import (
    IssueDetail,
    TodoDetail,
    load_issue_details,
    load_measurable_details,
    load_rock_details,
    load_scores,
    load_todo_details,
)
from ..summaries import completion_json
from .schemas import (
    CellOut,
    CompletionOut,
    GoalOut,
    IssueOut,
    IssueSourceOut,
    MilestoneOut,
    RockOut,
    ScorecardMeasurableOut,
    ScorecardOut,
    TodoOut,
    TodoSourceOut,
    TodosOut,
    UserRef,
)

# ------------------------------------------------------------------------------------------ numbers


def number(value: Decimal | None) -> float | None:
    """A stored numeric (numeric(16,4), at most 4 decimals, |v| < 10^12) as a JSON number. Its shortest
    float representation reproduces the decimal (3.0000 -> 3.0, 4.5000 -> 4.5): no float noise."""
    return None if value is None else float(value)


def goal_out(goal: Goal) -> GoalOut:
    return GoalOut(type=goal.type, value=number(goal.value), min=number(goal.min), max=number(goal.max))


# ------------------------------------------------------------------------------------------ scorecard


def cell_out(measurable_id: str, goal: Goal, week: date, value: Decimal | None, now: datetime) -> CellOut:
    """One Scorecard cell; its status is RULE-1 judged against the current week at `now`."""
    return CellOut(
        measurable_id=measurable_id,
        week_start=week.isoformat(),
        value=number(value),
        status=measurable_status(goal, value, week, current_week(now)),
    )


def scorecard(db: Session, team_id: str, now: datetime) -> ScorecardOut:
    conn = db.connection()
    weeks = scorecard_weeks(now)
    measurables = load_measurable_details(conn, team_id)
    scores = load_scores(conn, [team_id], weeks)
    return ScorecardOut(
        weeks=[w.isoformat() for w in weeks],
        current_week=current_week(now).isoformat(),
        last_closed_week=last_closed_week(now).isoformat(),
        measurables=[
            ScorecardMeasurableOut(
                id=m.row.id,
                name=m.name,
                unit=m.unit,
                owner=UserRef(id=m.owner_id, name=m.owner_name),
                goal=goal_out(m.row.goal),
                cells=[cell_out(m.row.id, m.row.goal, w, scores.get((m.row.id, w)), now) for w in weeks],
            )
            for m in measurables
        ],
    )


# ------------------------------------------------------------------------------------------ issues


def issue_out(d: IssueDetail) -> IssueOut:
    source = None
    if d.source_measurable_id is not None and d.source_week_start is not None:
        source = IssueSourceOut(
            measurable_id=d.source_measurable_id,
            measurable_name=d.source_measurable_name or "",
            week_start=d.source_week_start.isoformat(),
        )
    return IssueOut(
        id=d.row.id,
        team_id=d.row.team_id,
        title=d.title,
        owner=UserRef(id=d.owner_id, name=d.owner_name),
        priority=d.row.priority,
        created_at=format_ts(d.row.created_at),
        solved_at=None if d.row.solved_at is None else format_ts(d.row.solved_at),
        resolution_note=d.resolution_note,
        source=source,
    )


def unsolved_issues(db: Session, team_id: str, now: datetime) -> list[IssueOut]:
    """IS-1: unsolved as of now, in Issue order (RULE-6: priority 5..1, then none; oldest first; id)."""
    details = {
        d.row.id: d for d in load_issue_details(db.connection(), team_id, now) if d.row.solved_at is None
    }
    return [issue_out(details[f.id]) for f in issue_order(d.row.facts for d in details.values())]


def solved_issues(db: Session, team_id: str, now: datetime) -> list[IssueOut]:
    """IS-2: solved as of now, most recently solved first; ties (same second) by id ascending."""
    solved = [d for d in load_issue_details(db.connection(), team_id, now) if d.row.solved_at is not None]
    solved.sort(key=lambda d: d.row.id)  # stable sorts: id ascending within equal solved_at
    solved.sort(key=_solved_at, reverse=True)
    return [issue_out(d) for d in solved]


def _solved_at(d: IssueDetail) -> datetime:
    assert d.row.solved_at is not None
    return d.row.solved_at


def issues_by_id(db: Session, team_id: str, ids: Collection[str], now: datetime) -> list[IssueOut]:
    """Exactly these Issues of the team, sorted by id (e.g. a meeting's `issues_solved`)."""
    return [issue_out(d) for d in load_issue_details(db.connection(), team_id, now, ids)]


def one_issue(db: Session, team_id: str, issue_id: str, now: datetime) -> IssueOut:
    found = issues_by_id(db, team_id, [issue_id], now)
    if not found:
        raise not_found("Issue not found")
    return found[0]


# ------------------------------------------------------------------------------------------ to-dos


def todo_out(d: TodoDetail, local_today: date) -> TodoOut:
    return TodoOut(
        id=d.row.id,
        team_id=d.row.team_id,
        title=d.title,
        owner=UserRef(id=d.owner_id, name=d.owner_name),
        due_date=d.row.due_date.isoformat(),
        done_at=None if d.row.done_at is None else format_ts(d.row.done_at),
        created_at=format_ts(d.row.created_at),
        overdue=is_overdue(d.row.due_date, d.row.done_at, local_today),
        source_issue=None
        if d.source_issue_id is None
        else TodoSourceOut(id=d.source_issue_id, title=d.source_issue_title or ""),
    )


def _todo_sort_key(d: TodoDetail) -> tuple[date, datetime, str]:
    return (d.row.due_date, d.row.created_at, d.row.id)


def todos(db: Session, team_id: str, now: datetime) -> TodosOut:
    """TD-1/TD-2: the team's To-Dos (due_date, created_at, id) with overdue flags (RULE-3) and the last
    closed week's completion (RULE-2)."""
    details = sorted(load_todo_details(db.connection(), team_id, now), key=_todo_sort_key)
    local_today = today(now)
    week = last_closed_week(now)
    completion = completion_json([d.row for d in details], week)
    return TodosOut(
        todos=[todo_out(d, local_today) for d in details],
        last_closed_week=week.isoformat(),
        completion=None if completion is None else CompletionOut(**completion),
    )


def todos_by_id(db: Session, team_id: str, ids: Collection[str], now: datetime) -> list[TodoOut]:
    """Exactly these To-Dos of the team, in the To-Do list order (e.g. a meeting's `todos_created`)."""
    details = sorted(load_todo_details(db.connection(), team_id, now, ids), key=_todo_sort_key)
    local_today = today(now)
    return [todo_out(d, local_today) for d in details]


def one_todo(db: Session, team_id: str, todo_id: str, now: datetime) -> TodoOut:
    found = todos_by_id(db, team_id, [todo_id], now)
    if not found:
        raise not_found("To-Do not found")
    return found[0]


# ------------------------------------------------------------------------------------------ rocks


def rocks(db: Session, team_id: str, now: datetime) -> list[RockOut]:
    """RK-1: the current quarter's Rocks (INT-12), status (RULE-4) and progress (RULE-5, INT-5)."""
    local_today = today(now)
    out: list[RockOut] = []
    for r in load_rock_details(db.connection(), team_id, quarter_of(local_today)):
        status = rock_status(r.row.status, r.row.milestones, local_today)
        out.append(
            RockOut(
                id=r.row.id,
                title=r.title,
                owner=UserRef(id=r.owner_id, name=r.owner_name),
                quarter=r.row.quarter,
                status=status,
                progress_percent=rock_progress(status, r.row.milestones),
                milestones=[
                    MilestoneOut(id=m.id, title=m.title, due_date=m.due_date.isoformat(), done=m.done)
                    for m in r.milestones
                ],
            )
        )
    return out
