"""Request and response models shared by every router (contracts.md sections 1 and 4).

Request bodies subclass `StrictBody`:
- unknown fields are refused (`extra="forbid"`), so server-owned fields (owner_id, due_date, done_at,
  created_at, team_id, user_id, solved_at, ...) can never be set by a client (API-11b);
- no type coercion (`strict=True`): `"12"` or `true` for a number, `1` for a boolean or a string -> 422;
- NaN and +/-Infinity are refused for every float/decimal field (`allow_inf_nan=False`).
Bodies are parsed from JSON with `app.api.body.parse_body`, never by FastAPI itself (see that module for
why), so JSON-mode strictness applies: ISO date strings are accepted for `date` fields, numbers must be
JSON numbers.

Text fields use the `Title` / `Note` types: trimmed, then 1..200 / 1..2000 characters (contracts.md 4).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

TITLE_MAX = 200
NOTE_MAX = 2000
ID_MAX = 100

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NOTE_MAX)]
# An id in a request body (e.g. a To-Do's owner_id): a JSON string, never a number. Whether it names a
# real row of the right team is checked by the route (422 if not, AUTH-5).
EntityId = Annotated[str, StringConstraints(min_length=1, max_length=ID_MAX)]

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
