"""JSON request bodies, parsed AFTER authorization (contracts.md section 1, "Check order").

The contract's check order is 401 -> team 404 -> resource 404 -> 403 -> 422 -> 409. FastAPI, left to
itself, reads and validates a declared body parameter before the route runs and decodes the JSON before
any dependency runs, so an outsider sending an invalid body to another team's endpoint would get 422
instead of the 404 that hides the team (API-01b), and an Observer would get 422 instead of 403.

So routes never declare a Pydantic body parameter. The pattern for every write route is:

    @router.post("/teams/{team_id}/issues", status_code=201,
                 openapi_extra=json_body(IssueCreate), responses=error_responses(401, 403, 404, 422))
    def create_issue(ctx: TeamCtx, db: DB, raw: RawBody) -> IssueOut:
        issue = get_in_team(db, Issue, ctx.team_id, issue_id)   # 404 (resource), if any
        require_writer(ctx)                                     # 403
        body = parse_body(IssueCreate, raw)                     # 422 (and 413)
        ...                                                     # 409 state checks, then commit
        db.commit()
        broadcaster.invalidate(...)                             # only after the commit

`RawBody` only reads bytes and never raises, so its position in the signature does not matter. Path
parameters that need parsing (a week date) are declared as `str` and parsed in the route after the role
check, for the same reason. `json_body(Model)` documents the body in OpenAPI (PLAT-5, API-25) as a
component schema, exactly as a declared body parameter would.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ValidationError

from ..errors import ApiError, validation_details

MAX_BODY_BYTES = 64 * 1024  # every request body in this API is a few hundred bytes


_BODY_MODELS: dict[str, type[BaseModel]] = {}


@dataclass(frozen=True)
class RawJson:
    data: bytes
    too_large: bool = False


async def read_raw_body(request: Request) -> RawJson:
    """Read at most MAX_BODY_BYTES of the request body. Never raises: parse_body reports problems."""
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            return RawJson(b"", too_large=True)
        chunks.append(chunk)
    return RawJson(b"".join(chunks))


RawBody = Annotated[RawJson, Depends(read_raw_body)]


def parse_body[M: BaseModel](model: type[M], raw: RawJson) -> M:
    """Validate a JSON body against a strict model: 413 if too large, else 422 with {field, message}
    details (a body that is missing or not JSON at all is reported on the field "body")."""
    if raw.too_large:
        raise ApiError(413, "payload_too_large", "Request body too large")
    if not raw.data.strip():
        raise ApiError(
            422,
            "validation_error",
            "Invalid input",
            [{"field": "body", "message": "A JSON body is required"}],
        )
    try:
        return model.model_validate_json(raw.data)
    except ValidationError as exc:
        raise ApiError(
            422, "validation_error", "Invalid input", validation_details(exc.errors(include_url=False))
        ) from None


def json_body(model: type[BaseModel], *, required: bool = True) -> dict[str, Any]:
    """`openapi_extra` for a route that parses `model` with parse_body: documents the request body."""
    existing = _BODY_MODELS.setdefault(model.__name__, model)
    if existing is not model and existing.model_json_schema() != model.model_json_schema():
        raise ValueError(f"two different request body models are named {model.__name__}")
    return {
        "requestBody": {
            "required": required,
            "content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{model.__name__}"}}},
        }
    }


def install_openapi(app: FastAPI) -> None:
    """Add the request body models of json_body() to the OpenAPI components (FastAPI generates and
    caches the rest of the document as usual)."""
    generate = app.openapi

    def openapi() -> dict[str, Any]:
        doc = generate()
        schemas = doc.setdefault("components", {}).setdefault("schemas", {})
        for name, model in sorted(_BODY_MODELS.items()):
            if name in schemas:
                continue
            schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
            for def_name, definition in schema.pop("$defs", {}).items():
                schemas.setdefault(def_name, definition)
            schemas[name] = schema
        return doc

    app.openapi = openapi  # type: ignore[method-assign]
