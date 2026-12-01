"""Request and response models shared by every router (contracts.md sections 1 and 4).

Request bodies subclass `StrictBody`:
- unknown fields are refused (`extra="forbid"`), so server-owned fields (owner_id, due_date, done_at,
  created_at, team_id, user_id, solved_at, ...) can never be set by a client (API-11b);
- no type coercion (`strict=True`): `"12"` or `true` for a number, `1` for a boolean or a string -> 422;
- NaN and +/-Infinity are refused for every float field (`allow_inf_nan=False`).
Bodies are decoded by `app.api.body.parse_body` (never by FastAPI itself; see that module for why) with
JSON numbers that have a fraction or exponent as exact Decimals, then validated in strict Python mode:
integer fields refuse `2.0`, text fields refuse numbers, and `date` fields would refuse ISO strings (no
body has one). A number that must be a JSON number uses `JsonNumber` (strings, booleans and non-finite
values refused, exact Decimal, score bounds), never a plain `Decimal`.

Text fields use the `Title` / `Note` types: trimmed, then 1..200 / 1..2000 characters (contracts.md 4),
with at least one visible character (not only spaces, zero-width or format characters such as U+200B or
U+202E) and no control characters (Unicode category Cc: C0, DEL, C1; NUL included). A Note may contain
line breaks and tabs (a multi-line resolution note); a Title may not. Any other Unicode (accents, CJK,
emoji, right-to-left scripts) is accepted.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    WithJsonSchema,
)

from ..domain.agenda import Section
from ..domain.rules import GoalType, RockStatus, Status

TITLE_MAX = 200
NOTE_MAX = 2000
ID_MAX = 100

# No NUL bytes anywhere: Postgres text cannot store them (the driver would raise instead of storing).
NO_NUL = r"^[^\x00]*$"

NOTE_LAYOUT_CHARACTERS = frozenset("\n\r\t")


def _text_checker(allowed_controls: frozenset[str]) -> Callable[[str], str]:
    def check(value: str) -> str:
        if any(unicodedata.category(ch) == "Cc" and ch not in allowed_controls for ch in value):
            raise ValueError("must not contain control characters")
        # Z* = separators (spaces), C* = control, format (zero-width, bidi overrides), surrogate, private
        # use and unassigned code points: none of them is something a reader can see.
        if not any(unicodedata.category(ch)[0] not in "ZC" for ch in value):
            raise ValueError("must contain a visible character")
        return value

    return check


Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX, pattern=NO_NUL),
    AfterValidator(_text_checker(frozenset())),
]
Note = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=NOTE_MAX, pattern=NO_NUL),
    AfterValidator(_text_checker(NOTE_LAYOUT_CHARACTERS)),
]
# An id in a request body (e.g. a To-Do's owner_id): a JSON string, never a number. Whether it names a
# real row of the right team is checked by the route (422 if not, AUTH-5).
EntityId = Annotated[str, StringConstraints(min_length=1, max_length=ID_MAX, pattern=NO_NUL)]

SCORE_LIMIT_DIGITS = 12  # numeric(16,4): |value| < 10^12
SCORE_PLACES = 4
SCORE_STEP = Decimal(1).scaleb(-SCORE_PLACES)  # Decimal("0.0001")


class NonFinite:
    """`NaN`, `Infinity` or `-Infinity` in a request body's JSON text (not standard JSON). app.api.body
    decodes them to this marker instead of a float, so the field they were sent for refuses them with a
    422 on that field: no field type accepts the marker, and JsonNumber names the reason."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __repr__(self) -> str:
        return self.text


class OutOfRange:
    """A JSON number whose exponent is beyond what Python's decimal module can represent at all (e.g.
    `1E+9999999999999999999999`). app.api.body decodes it to this marker, so JsonNumber refuses it with the
    range message (422 on that field) instead of the decoder raising."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __repr__(self) -> str:
        return self.text


RANGE_MESSAGE = "must be greater than -10^12 and less than 10^12"


def _json_number(value: object) -> Decimal:
    """A JSON number (never a string or boolean) as its exact Decimal: finite, |v| < 10^12, at most 4
    decimal places. Request bodies arrive as int or Decimal (app.api.body), exactly as written.

    Only exact operations are used before the value is known to be in range: `adjusted()` (the exponent
    of the most significant digit) and the digit tuple, never `abs()`, `normalize()` or a comparison with
    context arithmetic, which overflow or round for exponents like `1e1000000`. Trailing zeros past the 4th
    place are not precision (`1.50000` is 1.5), so they are accepted. The result is the value quantized to
    exactly 4 places, which is what numeric(16,4) stores (and what Postgres can parse, unlike `0E+1000000`).
    """
    if isinstance(value, NonFinite):
        raise ValueError("must be a finite number")
    if isinstance(value, OutOfRange):
        raise ValueError(RANGE_MESSAGE)
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        raise ValueError("must be a JSON number")
    # app.api.body decodes every JSON number with a fraction or exponent as the exact Decimal written
    # (parse_float=Decimal), never as a float, so no digit is lost or invented before these checks.
    number = Decimal(value)
    if not number.is_finite():
        raise ValueError("must be a finite number")
    sign, digits, exponent = number.as_tuple()
    assert isinstance(exponent, int)  # finite
    is_zero = not any(digits)
    # |v| < 10^12  <=>  v == 0 or its most significant digit is at most the 10^11 place.
    if not is_zero and number.adjusted() >= SCORE_LIMIT_DIGITS:
        raise ValueError(RANGE_MESSAGE)
    if exponent < -SCORE_PLACES:
        extra = -SCORE_PLACES - exponent  # digits written past the 4th decimal place
        if any(digits[-extra:]):
            raise ValueError(f"can have at most {SCORE_PLACES} decimal places")
        digits = digits[:-extra] or (0,)  # only zeros there: drop them, exactly
        exponent = -SCORE_PLACES
    if is_zero:
        return Decimal(0).quantize(SCORE_STEP)
    # In range with at most 4 places: at most 16 significant digits, so the quantize below is exact.
    return Decimal((sign, digits, exponent)).quantize(SCORE_STEP)


# A score-like number (contracts.md section 1, "Scores"). Validated before Pydantic's own Decimal parsing,
# which would accept "12", " 12 " or "1e3" as strings even in strict mode.
JsonNumber = Annotated[Decimal, BeforeValidator(_json_number), WithJsonSchema({"type": "number"})]

# A stored numeric in a response (scores, goal values: numeric(16,4), at most 4 decimals, |v| < 10^12), kept
# exact as the stored Decimal. The Scorecard routes render it as an exact JSON number (app/api/exact_json.py):
# 3.0000 -> 3.0, 4.5000 -> 4.5. A plain JSON dump falls back to the nearest float, which is exact for every
# value with at most 15 significant digits.
ExactNumber = Annotated[
    Decimal, PlainSerializer(float, return_type=float, when_used="json"), WithJsonSchema({"type": "number"})
]

Role = Literal["admin", "team_member", "observer"]


def _drop_default(schema: dict[str, Any]) -> None:
    schema.pop("default", None)


def expected_field(description: str) -> Any:
    """An optional compare-and-set field (INT-21: `expected`, `expected_priority`). Absent and an explicit
    `null` mean different things (last write wins vs "I saw nothing stored"; routes tell them apart with
    `model_fields_set`), so the schema documents it as optional with NO default: a `"default": null` would
    tell clients that leaving it out is the same as sending `null`."""
    return Field(default=None, description=description, json_schema_extra=_drop_default)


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


class GoalOut(BaseModel):
    """`value` for at_least / at_most / exactly; `min` and `max` for between; the others are null."""

    type: GoalType
    value: ExactNumber | None = None
    min: ExactNumber | None = None
    max: ExactNumber | None = None


class CellOut(BaseModel):
    measurable_id: str
    week_start: str
    value: ExactNumber | None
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


# ------------------------------------------------------------------------------------------ meetings
# contracts.md section 4, "Meetings". Built by app/api/meeting_views.py from the same loaders and rules the
# rules report uses (INT-1 issues/to-dos during the meeting, INT-3 reviewed week, RULE-7 rating).


class AgendaItemOut(BaseModel):
    section: Section
    title: str
    minutes: int


class AttendeeOut(BaseModel):
    id: str
    name: str
    role: Role


class RatingOut(BaseModel):
    user_id: str
    rating: int


class MeetingStateOut(BaseModel):
    """The live meeting (or an ended one). The timer is derived from `section_started_at` and the server
    clock (MT-5): `section_elapsed_seconds` = whole seconds since the section started (stopped at
    `ended_at` once the meeting has ended, INT-18), `over_time` = elapsed > limit (equal is not over). The
    server never advances a section by itself."""

    id: str
    team_id: str
    status: Literal["active", "ended"]
    facilitator: UserRef
    started_at: str
    ended_at: str | None
    section: Section
    section_started_at: str
    section_limit_seconds: int
    section_elapsed_seconds: int
    over_time: bool
    server_now: str  # millisecond precision
    agenda: list[AgendaItemOut]
    attendees: list[AttendeeOut]  # sorted by id
    ratings: list[RatingOut]  # sorted by user_id
    average_rating: float | None  # one decimal, half up (RULE-7)
    scorecard_week: str  # last closed week at the start (INT-3)
    issues_solved: list[IssueOut]  # during this meeting (INT-1), sorted by id
    todos_created: list[TodoOut]  # during this meeting (INT-1), in To-Do list order


class ActiveMeetingOut(BaseModel):
    meeting: MeetingStateOut | None


class SummaryMeasurableOut(BaseModel):
    id: str
    name: str
    status: Status


class SummaryIssueOut(BaseModel):
    id: str
    title: str


class SummaryTodoOut(BaseModel):
    id: str
    title: str
    owner: UserRef


class SummaryOut(BaseModel):
    """An ended meeting's summary (MT-9). The id lists are sorted as plain strings and the object lists by
    id. `measurable_status` and the id lists are exactly the rules report's `meetings` block."""

    meeting_id: str
    team_id: str
    started_at: str
    ended_at: str
    scorecard_week: str
    measurable_status: dict[str, Status]
    issues_solved: list[str]
    todos_created: list[str]
    attendee_ids: list[str]
    rating: float | None
    measurables: list[SummaryMeasurableOut]
    issues: list[SummaryIssueOut]
    todos: list[SummaryTodoOut]
    attendees: list[UserRef]


class LastSummaryOut(BaseModel):
    """The summary of the team's most recently ended meeting, or null when none has ended yet."""

    summary: SummaryOut | None
