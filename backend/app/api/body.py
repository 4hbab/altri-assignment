"""JSON request bodies, parsed AFTER authorization (contracts.md section 1, "Check order").

The contract's check order is 401 -> team 404 -> resource 404 -> 403 -> 422 -> 409. FastAPI, left to
itself, reads and validates a declared body parameter before the route runs and decodes the JSON before
any dependency runs, so an outsider sending an invalid body to another team's endpoint would get 422
instead of the 404 that hides the team (API-01b), and an Observer would get 422 instead of 403.

So routes never declare a Pydantic body parameter. The pattern for every write route is:

    @router.post("/issues/{issue_id}/solve", openapi_extra=json_body(SolveIn),
                 responses=error_responses(401, 403, 404, 409, 413, 415, 422))
    def solve_issue(request: Request, ctx: TeamCtx, db: DB, raw: RawBody, issue_id: str) -> IssueOut:
        issue = get_in_team(db, Issue, ctx.team_id, issue_id)   # 404 (resource), if the route has one
        require_writer(ctx)                                     # 403
        body = parse_body(SolveIn, raw)                         # 422 (and 413)
        ...                                                     # 409 state checks, then commit
        db.commit()
        publish(request, ctx.team_id, ["issues"])               # only after the commit (app/api/writes.py)

`RawBody` only reads bytes and never raises, so its position in the signature does not matter.

Path AND query parameters are declared as plain `str` and parsed in the route after the role check, for the
same reason: FastAPI validates a typed parameter (`week: date`, `status: Literal[...]`) before the route
runs, which would answer 422 where the contract wants 404 or 403. `register_routers` refuses to start an
app whose routes break these rules (app/api/__init__.py). `json_body(Model)` documents the body in OpenAPI
(PLAT-5, API-25) as a component schema, exactly as a declared body parameter would.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ValidationError

from ..errors import ApiError, validation_details
from .schemas import NonFinite, OutOfRange

MAX_BODY_BYTES = 64 * 1024  # every request body in this API is a few hundred bytes


_BODY_MODELS: dict[str, type[BaseModel]] = {}


def _decimal(text: str) -> Decimal | OutOfRange:
    """A JSON number with a fraction or exponent, as the exact Decimal written. An exponent beyond what
    the decimal module can represent (`1E+9999999999999999999999`) becomes the OutOfRange marker, which
    every field refuses with a 422 on that field (never a 500)."""
    try:
        return Decimal(text)
    except InvalidOperation:
        return OutOfRange(text)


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
    details (a body that is missing or not JSON at all is reported on the field "body").

    The JSON text is decoded with `parse_float=Decimal`: a number with a fraction or exponent becomes the
    exact Decimal written, never a binary float, so `999999999999.0003` keeps its last digit and
    `1.00000000000000001` keeps the decimals that make it invalid (contracts.md section 1, "Scores").
    The decoded value is then validated in Pydantic's strict Python mode: integer fields refuse a Decimal
    (`2.0`, `7.5`), text fields refuse numbers, and `JsonNumber` accepts int and Decimal only."""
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
        data = json.loads(raw.data, parse_float=_decimal, parse_constant=NonFinite)
    except (ValueError, RecursionError):  # not JSON (UnicodeDecodeError is a ValueError too)
        raise ApiError(
            422,
            "validation_error",
            "Invalid input",
            [{"field": "body", "message": "The body must be valid JSON"}],
        ) from None
    try:
        return model.model_validate(data)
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


VALIDATION_SCHEMAS = ("HTTPValidationError", "ValidationError")


def install_openapi(app: FastAPI) -> None:
    """Finish the OpenAPI document FastAPI generates (and caches as usual):
    - add the request body models of json_body() to the components; a body model whose name is taken by a
      different schema is an error, never a silent overwrite or skip;
    - FastAPI documents its own 422 shape (`HTTPValidationError`) on every route with parameters, but this
      API only ever answers with the error envelope (`ErrorOut`), so those responses point at `ErrorOut`
      and FastAPI's two validation schemas are removed."""
    generate = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        doc = generate()
        schemas = doc.setdefault("components", {}).setdefault("schemas", {})
        for name, model in sorted(_BODY_MODELS.items()):
            schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
            for def_name, definition in schema.pop("$defs", {}).items():
                if schemas.setdefault(def_name, definition) != definition:
                    raise ValueError(f"OpenAPI schema name collision: {def_name}")
            if schemas.setdefault(name, schema) != schema:
                raise ValueError(f"OpenAPI schema name collision: request body {name}")
        error_ref = {"$ref": "#/components/schemas/ErrorOut"}
        for item in doc.get("paths", {}).values():
            for operation in item.values():
                response = operation.get("responses", {}).get("422") if isinstance(operation, dict) else None
                if response is None:
                    continue
                content = response.get("content", {}).get("application/json", {})
                if content.get("schema", {}).get("$ref", "").endswith("/HTTPValidationError"):
                    response["description"] = "Invalid input; `details` lists {field, message}"
                    content["schema"] = error_ref
        if "ErrorOut" not in schemas:  # every app/api route documents its errors with error_responses()
            raise ValueError("the ErrorOut schema is missing from the OpenAPI components")
        for name in VALIDATION_SCHEMAS:
            schemas.pop(name, None)
        app.openapi_schema = doc
        return doc

    app.openapi = openapi  # type: ignore[method-assign]
