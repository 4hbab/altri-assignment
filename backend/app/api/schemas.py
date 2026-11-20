"""Request and response models shared by every router (contracts.md sections 1 and 4).

Request bodies subclass `StrictBody`:
- unknown fields are refused (`extra="forbid"`), so server-owned fields (owner_id, due_date, done_at,
  created_at, team_id, user_id, solved_at, ...) can never be set by a client (API-11b);
- no type coercion (`strict=True`): `"12"` or `true` for a number, `1` for a boolean or a string -> 422;
- NaN and +/-Infinity are refused for every float field (`allow_inf_nan=False`).
Bodies are parsed from JSON with `app.api.body.parse_body`, never by FastAPI itself (see that module for
why), so JSON-mode strictness applies: ISO date strings are accepted for `date` fields. Caveat: a plain
`Decimal` field accepts numeric STRINGS ("12", "1e3") even in strict JSON mode, so a number that must be a
JSON number uses `JsonNumber` (strings and booleans refused, exact Decimal, score bounds), never `Decimal`.
Strings never contain a NUL byte (`Title`, `Note`, `EntityId`).

Text fields use the `Title` / `Note` types: trimmed, then 1..200 / 1..2000 characters (contracts.md 4).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, StringConstraints, WithJsonSchema

TITLE_MAX = 200
NOTE_MAX = 2000
ID_MAX = 100

# No NUL bytes anywhere: Postgres text cannot store them (the driver would raise instead of storing).
NO_NUL = r"^[^\x00]*$"

Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX, pattern=NO_NUL)
]
Note = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NOTE_MAX, pattern=NO_NUL)
]
# An id in a request body (e.g. a To-Do's owner_id): a JSON string, never a number. Whether it names a
# real row of the right team is checked by the route (422 if not, AUTH-5).
EntityId = Annotated[str, StringConstraints(min_length=1, max_length=ID_MAX, pattern=NO_NUL)]

SCORE_LIMIT = Decimal(10) ** 12  # numeric(16,4): |value| < 10^12
SCORE_PLACES = 4


def _json_number(value: object) -> Decimal:
    """A JSON number (never a string or boolean) as its exact Decimal: finite, |v| < 10^12, at most 4
    decimal places. A float's str() is its shortest repr, which reproduces the number as written for
    everything numeric(16,4) can hold, so `1.2345` stays 1.2345 and `1.23456` keeps its fifth decimal."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("must be a JSON number")
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("must be a finite number")
    if not abs(number) < SCORE_LIMIT:
        raise ValueError("must be greater than -10^12 and less than 10^12")
    exponent = number.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -SCORE_PLACES:
        raise ValueError(f"can have at most {SCORE_PLACES} decimal places")
    return number


# A score-like number (contracts.md section 1, "Scores"). Validated before Pydantic's own Decimal parsing,
# which would accept "12", " 12 " or "1e3" as strings even in strict mode.
JsonNumber = Annotated[Decimal, BeforeValidator(_json_number), WithJsonSchema({"type": "number"})]

Role = Literal["admin", "team_member", "observer"]


class StrictBody(BaseModel):
    """Base class of every request body."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


# ------------------------------------------------------------------------------------------ responses


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorOut(BaseModel):
    """The one error envelope (contracts.md section 1)."""

    error: ErrorBody


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI `responses` entries documenting the error envelope for the given statuses."""
    descriptions = {
        401: "No or invalid session",
        403: "Not allowed for the caller's role or position, or a cross-origin write",
        404: "Not found, or in a team the caller cannot access (identical body)",
        409: "State conflict",
        413: "Request body too large",
        415: "A write whose body is not application/json",
        422: "Invalid input; `details` lists {field, message}",
    }
    return {s: {"model": ErrorOut, "description": descriptions.get(s, "Error")} for s in statuses}


class UserOut(BaseModel):
    id: str
    name: str
    role: Role


class UserRef(BaseModel):
    id: str
    name: str


class TeamRef(BaseModel):
    id: str
    name: str


class MeOut(UserOut):
    teams: list[TeamRef]


class TeamDetailOut(BaseModel):
    id: str
    name: str
    members: list[UserOut]  # sorted by id
    owner_candidates: list[UserRef]  # INT-6, sorted by name


# ------------------------------------------------------------------------------------------ team page
# contracts.md section 4, "Scorecard", "Issues", "To-Dos", "Rocks". Dates are `YYYY-MM-DD` (company time);
# timestamps are strings rendered by app.clock.format_ts (UTC, `Z`, whole seconds). Every computed value
# (status, overdue, completion, order, progress) comes from app/domain via app/queries.py, never from here.

Status = Literal["on_track", "off_track", "pending"]
RockStatus = Literal["on_track", "off_track", "complete"]
GoalType = Literal["at_least", "at_most", "between", "exactly"]


class GoalOut(BaseModel):
    """`value` for at_least / at_most / exactly; `min` and `max` for between; the others are null."""

    type: GoalType
    value: float | None = None
    min: float | None = None
    max: float | None = None


class CellOut(BaseModel):
    measurable_id: str
    week_start: str
    value: float | None
    status: Status


class ScorecardMeasurableOut(BaseModel):
    id: str
    name: str
    unit: str
    owner: UserRef
    goal: GoalOut
    cells: list[CellOut]  # one per week, same order as Scorecard.weeks


class ScorecardOut(BaseModel):
    weeks: list[str]  # the 13 Mondays, ascending, ending with the current week
    current_week: str
    last_closed_week: str
    measurables: list[ScorecardMeasurableOut]  # sorted by id


class IssueSourceOut(BaseModel):
    measurable_id: str
    measurable_name: str
    week_start: str


class IssueOut(BaseModel):
    id: str
    team_id: str
    title: str
    owner: UserRef
    priority: int | None
    created_at: str
    solved_at: str | None
    resolution_note: str | None
    source: IssueSourceOut | None


class TodoSourceOut(BaseModel):
    id: str
    title: str


class TodoOut(BaseModel):
    id: str
    team_id: str
    title: str
    owner: UserRef
    due_date: str
    done_at: str | None
    created_at: str
    overdue: bool
    source_issue: TodoSourceOut | None


class CompletionOut(BaseModel):
    due: int
    done: int
    rate_percent: int
    meets_target: bool


class TodosOut(BaseModel):
    todos: list[TodoOut]  # sorted by due_date, then created_at, then id
    last_closed_week: str
    completion: CompletionOut | None  # null when nothing was due in the last closed week


class MilestoneOut(BaseModel):
    id: str
    title: str
    due_date: str
    done: bool


class RockOut(BaseModel):
    id: str
    title: str
    owner: UserRef
    quarter: str
    status: RockStatus
    progress_percent: int
    milestones: list[MilestoneOut]  # sorted by due_date, then id
