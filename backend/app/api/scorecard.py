"""Scorecard: the grid, score edits and Make it an Issue (SC-1..3, RULE-1, RULE-8, INT-9, BONUS-2/INT-21;
contracts.md section 4, "Scorecard").

Every route follows the check order of app/api/deps.py: team 404 -> Measurable 404 -> Observer 403 ->
week and body 422 -> state. The `{week}` path parameter is a plain string parsed after the role check, so
an Observer or an outsider never learns whether a week is valid.

Make it an Issue is duplicate-free under concurrency because of the database, not a check-then-insert: the
partial unique index `uq_issues_one_unsolved_per_source` (source_measurable_id, source_week_start) WHERE
solved_at IS NULL, and `INSERT ... ON CONFLICT ... DO NOTHING RETURNING id`. Concurrent requests for the
same cell wait on the index entry of the first insert; once it commits they do nothing, and their next
statement (READ COMMITTED: a fresh snapshot) reads the Issue that won. So exactly one request answers 201
and every other one 200 with the same Issue (RULE-8, API-03). A solved linked Issue is outside the index
and does not block a new one (API-05).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Request, Response
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert

from .. import clock
from ..domain.rules import make_issue_title, measurable_status
from ..domain.time import current_week, scorecard_weeks
from ..errors import ApiError, validation_error
from ..models import Issue, Measurable, Score
from ..queries import exact, goal_of
from . import views
from .body import RawBody, json_body, parse_body
from .deps import DB, TeamCtx, get_in_team, require_writer
from .exact_json import decimal_text, exact_error_response, exact_response
from .schemas import CellOut, IssueOut, JsonNumber, ScorecardOut, StrictBody, error_responses, expected_field
from .writes import new_id, publish

router = APIRouter(prefix="/api/teams/{team_id}", tags=["scorecard"])

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ScoreIn(StrictBody):
    """`value`: a finite JSON number, |value| < 10^12, at most 4 decimal places; `null` clears the score.
    `expected` (optional, BONUS-2, INT-21): the score the client last saw, same rules as `value`; `null`
    means an empty cell. When present, the write applies only if the stored score still equals it."""

    value: JsonNumber | None
    expected: JsonNumber | None = expected_field(
        "Optional (INT-21): the score the client last saw; `null` = an empty cell. If present and the stored "
        "score differs (numeric comparison), 409 with the current cell in `details.current`. Leave it out "
        "for last write wins."
    )

    def has_expected(self) -> bool:
        """True when the client sent `expected` at all (an explicit `null` included)."""
        return "expected" in self.model_fields_set


def parse_date(raw: str) -> date:
    """The `{week}` path parameter as a date (`YYYY-MM-DD`), else 422 on the field `week`."""
    if not ISO_DATE.match(raw):
        raise validation_error("week", "Week must be a date (YYYY-MM-DD)")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise validation_error("week", "Week must be a date (YYYY-MM-DD)") from None


def parse_week(raw: str, now: datetime) -> date:
    """The `{week}` path parameter: a `YYYY-MM-DD` Monday within the 13-week window ending with the
    current week (so never a future week, INT-9). Anything else is 422 on the field `week`."""
    week = parse_date(raw)
    if week.weekday() != 0:
        raise validation_error("week", "Week must be a Monday")
    window = scorecard_weeks(now)
    if not window[0] <= week <= window[-1]:
        raise validation_error(
            "week", f"Week must be within the scorecard ({window[0].isoformat()} to {window[-1].isoformat()})"
        )
    return week


def stored_score(db: DB, measurable_id: str, week: date) -> Decimal | None:
    value = db.execute(
        select(Score.value).where(Score.measurable_id == measurable_id, Score.week_start == week)
    ).scalar_one_or_none()
    return None if value is None else exact(value, "score")


def unsolved_linked_issue(db: DB, measurable_id: str, week: date) -> str | None:
    """The cell's unsolved linked Issue (at most one: partial unique index), if any."""
    return db.execute(
        select(Issue.id).where(
            Issue.source_measurable_id == measurable_id,
            Issue.source_week_start == week,
            Issue.solved_at.is_(None),
        )
    ).scalar_one_or_none()


@router.get(
    "/scorecard",
    summary="The team's Scorecard",
    response_model=ScorecardOut,
    responses=error_responses(401, 404),
)
def get_scorecard(ctx: TeamCtx, db: DB) -> Response:
    """Measurables (sorted by id) x the 13 weeks ending with the current week; each cell's status is
    RULE-1 (boundaries on track; a closed week without a score is off track; the current week without one
    is pending). Scores and goal values are exact JSON numbers (`3.0`, `4.5`, `999999999999.0003`)."""
    return exact_response(views.scorecard(db, ctx.team_id, clock.now(db)))


@router.put(
    "/measurables/{measurable_id}/scores/{week}",
    summary="Set or clear a score",
    response_model=CellOut,
    openapi_extra=json_body(ScoreIn),
    responses=error_responses(401, 403, 404, 409, 413, 415, 422),
)
def put_score(
    request: Request, ctx: TeamCtx, db: DB, raw: RawBody, measurable_id: str, week: str
) -> Response:
    """Without `expected`: last write wins (SC-2). With `expected` (BONUS-2, INT-21): the write applies
    only if the stored score still equals it (`null` = empty cell), else 409 `conflict` with the current
    cell in `details.current` and nothing written. `{week}` must be a Monday within the 13 weeks shown,
    not in the future (INT-9); `value: null` clears the cell. Returns the cell with its recomputed status."""
    measurable = get_in_team(db, Measurable, ctx.team_id, measurable_id)
    require_writer(ctx)
    now = clock.now(db)
    week_start = parse_week(week, now)
    body = parse_body(ScoreIn, raw)
    goal = goal_of(measurable.goal_type, measurable.goal_value, measurable.goal_min, measurable.goal_max)

    if body.has_expected():
        outcome = write_score_if_unchanged(db, measurable.id, week_start, body.value, body.expected)
    else:
        write_score(db, measurable.id, week_start, body.value)
        outcome = "written"
    stored = stored_score(db, measurable.id, week_start)
    if outcome == "stale":
        db.rollback()  # nothing was written; nothing is published
        return stale_score_response(views.cell_out(measurable.id, goal, week_start, stored, now))
    db.commit()
    if outcome == "written":  # an empty cell confirmed empty changed nothing: nothing to refetch
        publish(request, ctx.team_id, ["scorecard"])
    return exact_response(views.cell_out(measurable.id, goal, week_start, stored, now))


def write_score(db: DB, measurable_id: str, week: date, value: Decimal | None) -> None:
    """Last write wins (SC-2): upsert, or delete for `None`."""
    key = (Score.measurable_id == measurable_id, Score.week_start == week)
    if value is None:
        db.execute(delete(Score).where(*key))
        return
    stmt = insert(Score).values(measurable_id=measurable_id, week_start=week, value=value)
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=[Score.measurable_id, Score.week_start], set_={"value": stmt.excluded.value}
        )
    )


ScoreWriteOutcome = Literal["written", "unchanged", "stale"]


def write_score_if_unchanged(
    db: DB, measurable_id: str, week: date, value: Decimal | None, expected: Decimal | None
) -> ScoreWriteOutcome:
    """Compare-and-set (BONUS-2, INT-21) in ONE conditional statement, so there is no window between the
    comparison and the write. "stale": the stored score did not equal `expected` (None = no row), nothing
    written. "written": it did, and `value` is now stored (None = no row). "unchanged": an empty cell
    cleared with `expected` None, which matches and writes nothing.

    - expected set:  `UPDATE ... WHERE value = :expected` / `DELETE ... WHERE value = :expected`. A
      concurrent writer that saw the same value waits for the winner's row lock, then re-checks the
      condition against the committed row (READ COMMITTED) and matches nothing.
    - expected None, value set: `INSERT ... ON CONFLICT DO NOTHING`; a concurrent insert of the same
      cell waits on the winner's index entry and then does nothing.
    - expected None, value None: nothing to write; it applies iff the cell is empty. The request writes
      nothing, so its read is its linearization point: no update can be lost.
    Values compare as numerics (3 = 3.0 = 3.0000)."""
    key = (Score.measurable_id == measurable_id, Score.week_start == week)
    if expected is None:
        if value is None:
            return "unchanged" if stored_score(db, measurable_id, week) is None else "stale"
        inserted = db.execute(
            insert(Score)
            .values(measurable_id=measurable_id, week_start=week, value=value)
            .on_conflict_do_nothing(index_elements=[Score.measurable_id, Score.week_start])
            .returning(Score.measurable_id)
        ).first()
        return "written" if inserted is not None else "stale"
    if value is None:
        changed = db.execute(
            delete(Score).where(*key, Score.value == expected).returning(Score.measurable_id)
        )
    else:
        changed = db.execute(
            update(Score)
            .where(*key, Score.value == expected)
            .values(value=value)
            .returning(Score.measurable_id)
            .execution_options(synchronize_session=False)
        )
    return "written" if changed.first() is not None else "stale"


def stale_score_response(current: CellOut) -> Response:
    """409 for a score write whose `expected` no longer matches (INT-21): the error envelope with the
    current cell (exact numbers) in `details.current`, so the client can show what is stored now."""
    shown = "empty" if current.value is None else decimal_text(current.value).removesuffix(".0")
    return exact_error_response(
        409,
        "conflict",
        f"Someone else changed this score (it is now {shown}); your value was not saved",
        {"current": current.model_dump(mode="python")},
    )


@router.post(
    "/measurables/{measurable_id}/scores/{week}/issue",
    status_code=201,
    summary="Make it an Issue",
    responses={
        200: {"model": IssueOut, "description": "The cell's existing unsolved Issue (nothing created)"},
        201: {"model": IssueOut, "description": "A new Issue, owned by the caller"},
        **error_responses(401, 403, 404, 409, 415, 422),
    },
)
def make_it_an_issue(
    request: Request, response: Response, ctx: TeamCtx, db: DB, measurable_id: str, week: str
) -> IssueOut:
    """SC-3, RULE-8: if the cell already has an unsolved linked Issue, that one is returned unchanged with
    200, whatever the cell's status is now (brief 2.5, 2.6). Otherwise an off-track cell becomes an Issue
    titled "<Measurable>, week of <Mon D>", owned by the caller and linked to (measurable, week); 201. A
    new Issue needs a Monday in the 13-week window and an off-track cell (not on track, not pending), else
    422. 409 only if the cell's Issue keeps changing concurrently (retry)."""
    measurable = get_in_team(db, Measurable, ctx.team_id, measurable_id)
    require_writer(ctx)
    now = clock.now(db)
    existing = unsolved_linked_issue(db, measurable.id, parse_date(week))
    if existing is not None:
        db.rollback()  # nothing was written
        response.status_code = 200
        return views.one_issue(db, ctx.team_id, existing, now)
    week_start = parse_week(week, now)
    goal = goal_of(measurable.goal_type, measurable.goal_value, measurable.goal_min, measurable.goal_max)
    status = measurable_status(
        goal, stored_score(db, measurable.id, week_start), week_start, current_week(now)
    )
    if status != "off_track":
        raise validation_error("week", f"Only an off-track cell can become an Issue (this one is {status})")

    created_at = clock.truncate_to_seconds(now)
    # Normally one pass. A second one is needed only if the unsolved Issue that blocked the insert was
    # solved before it could be read; then the cell is free again and the insert succeeds.
    for _ in range(3):
        inserted = db.execute(
            insert(Issue)
            .values(
                id=new_id("i"),
                team_id=ctx.team_id,
                title=make_issue_title(measurable.name, week_start),
                owner_id=ctx.user.id,
                priority=None,
                created_at=created_at,
                source_measurable_id=measurable.id,
                source_week_start=week_start,
            )
            .on_conflict_do_nothing(
                index_elements=[Issue.source_measurable_id, Issue.source_week_start],
                index_where=Issue.solved_at.is_(None),
            )
            .returning(Issue.id)
        ).scalar_one_or_none()
        if inserted is not None:
            db.commit()
            publish(request, ctx.team_id, ["issues"])
            return views.one_issue(db, ctx.team_id, inserted, now)
        existing = unsolved_linked_issue(db, measurable.id, week_start)
        if existing is not None:
            db.rollback()  # nothing was written
            response.status_code = 200
            return views.one_issue(db, ctx.team_id, existing, now)
    raise ApiError(409, "conflict", "The Issue for this cell changed concurrently; try again")
