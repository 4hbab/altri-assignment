"""The error envelope (contracts.md section 1).

Every error response, including unmatched routes, wrong methods, validation failures, non-JSON writes and
unexpected exceptions, has the body

    {"error": {"code": "...", "message": "...", "details": ...}}

Route code raises `ApiError` (or one of the helpers below); FastAPI/Starlette errors are translated here.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger("app.errors")

CODES_BY_STATUS = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    500: "internal_error",
}
DEFAULT_MESSAGES = {
    400: "Bad request",
    401: "Sign in required",
    403: "This action is not allowed for your role",
    404: "Not found",
    405: "Method not allowed",
    409: "Conflict",
    413: "Request body too large",
    415: "Content-Type must be application/json",
    422: "Invalid input",
    500: "Internal server error",
}


class ApiError(Exception):
    """An error with a contract code. `details` must be JSON-serializable."""

    def __init__(self, status: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def unauthenticated(message: str = DEFAULT_MESSAGES[401]) -> ApiError:
    return ApiError(401, "unauthenticated", message)


def forbidden(message: str = DEFAULT_MESSAGES[403]) -> ApiError:
    return ApiError(403, "forbidden", message)


def not_found(message: str = DEFAULT_MESSAGES[404]) -> ApiError:
    return ApiError(404, "not_found", message)


def conflict(message: str, details: Any = None) -> ApiError:
    return ApiError(409, "conflict", message, details)


def validation_error(field: str, message: str) -> ApiError:
    """A 422 for a rule checked in code (not by the request model); same shape as model validation."""
    return ApiError(422, "validation_error", DEFAULT_MESSAGES[422], [{"field": field, "message": message}])


def envelope(status: int, code: str, message: str, details: Any = None, headers: Any = None) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "details": jsonable_encoder(details)}}
    return JSONResponse(status_code=status, content=body, headers=headers)


def _field_name(loc: Sequence[Any]) -> str:
    parts = list(loc)
    if parts and parts[0] in ("body", "query", "path", "header", "cookie"):
        parts = parts[1:]
    return ".".join(str(p) for p in parts) or "body"


def validation_details(errors: Sequence[Any]) -> list[dict[str, str]]:
    details = []
    for err in errors:
        message = str(err.get("msg", "Invalid value"))
        if err.get("type") == "extra_forbidden":
            message = "Unknown field"
        details.append({"field": _field_name(err.get("loc", ())), "message": message})
    return details


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return envelope(exc.status, exc.code, exc.message, exc.details)


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    status = exc.status_code
    code = CODES_BY_STATUS.get(status, "error")
    detail = exc.detail if isinstance(exc.detail, str) else None
    # Starlette's default details ("Not Found") are replaced with the contract's wording.
    message = DEFAULT_MESSAGES.get(status, detail or "Error")
    return envelope(status, code, message, None, getattr(exc, "headers", None))


async def _request_validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    return envelope(422, "validation_error", DEFAULT_MESSAGES[422], validation_details(exc.errors()))


async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error", exc_info=exc)
    return envelope(500, "internal_error", DEFAULT_MESSAGES[500])


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _request_validation_error)
    app.add_exception_handler(Exception, _unexpected)


# ------------------------------------------------------------------------------------------ 415 / CSRF

STATE_CHANGING = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _has_body(headers: dict[bytes, bytes]) -> bool:
    if b"transfer-encoding" in headers:
        return True
    length = headers.get(b"content-length", b"").strip()
    return bool(length) and length != b"0"


def is_json_or_bodiless(headers: dict[bytes, bytes]) -> bool:
    """True when a state-changing request may proceed: its Content-Type is application/json (any
    parameters), or it has neither a Content-Type nor a body. Any other type (text/plain, form posts:
    the only bodies a cross-site page can send without a CORS preflight) is refused."""
    content_type = headers.get(b"content-type")
    if content_type is None:
        return not _has_body(headers)
    media_type = content_type.split(b";", 1)[0].strip().lower()
    return media_type == b"application/json"


class JsonOnlyWritesMiddleware:
    """CSRF defence in depth next to SameSite=Lax (contracts.md section 5, "Timers and CSRF"; API-11c):
    a POST/PUT/PATCH/DELETE that is not JSON gets 415 before any route code runs, so nothing is written.
    Pure ASGI, so WebSockets and streaming are untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in STATE_CHANGING:
            headers = {k.lower(): v for k, v in scope.get("headers", [])}
            if not is_json_or_bodiless(headers):
                response = envelope(415, "unsupported_media_type", DEFAULT_MESSAGES[415])
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
