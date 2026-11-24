"""The error envelope (contracts.md section 1).

Every error response, including unmatched routes, wrong methods, validation failures, non-JSON writes and
unexpected exceptions, has the body

    {"error": {"code": "...", "message": "...", "details": ...}}

Route code raises `ApiError` (or one of the helpers below); FastAPI/Starlette errors are translated here.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable, Sequence
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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
        kind = err.get("type")
        if kind == "extra_forbidden":
            message = "Unknown field"
        elif kind == "value_error" and message.startswith("Value error, "):
            message = message.removeprefix("Value error, ").capitalize()
        elif kind == "string_pattern_mismatch":
            message = "Must not contain a NUL character"  # NO_NUL is the only pattern on request strings
        # A body that is not JSON at all: FastAPI reports ("body", <byte offset>); the field is the body.
        field = "body" if kind == "json_invalid" else _field_name(err.get("loc", ()))
        details.append({"field": field, "message": message})
    return details


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return envelope(exc.status, exc.code, exc.message, exc.details)


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    status = exc.status_code
    code = CODES_BY_STATUS.get(status, "error")
    detail = exc.detail if isinstance(exc.detail, str) and exc.detail.strip() else None
    try:
        default_phrase = HTTPStatus(status).phrase
    except ValueError:
        default_phrase = None
    # Starlette's default detail (the status phrase, e.g. "Not Found") is replaced with the contract's
    # wording; a specific message someone raised is kept.
    if detail is not None and detail != default_phrase:
        message = detail
    else:
        message = DEFAULT_MESSAGES.get(status, detail or "Error")
    return envelope(status, code, message, None, getattr(exc, "headers", None))


async def _request_validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    return envelope(422, "validation_error", DEFAULT_MESSAGES[422], validation_details(exc.errors()))


async def _data_error(_: Request, exc: Exception) -> JSONResponse:
    """Safety net: input the database refused as a value (e.g. a NUL byte that slipped past validation)
    is the client's invalid input, not a server error. The request's transaction is rolled back."""
    log.warning("database refused a value: %s", type(exc).__name__)
    return envelope(
        422, "validation_error", DEFAULT_MESSAGES[422], [{"field": "body", "message": "Invalid value"}]
    )


async def _integrity_error(_: Request, exc: Exception) -> JSONResponse:
    """Safety net: a write the database's constraints or role triggers refused (migration 0002) that the
    API's own checks let through is a conflict with the stored data, not a server error. Nothing is
    written (the transaction is rolled back); the constraint's name is logged, not returned."""
    assert isinstance(exc, IntegrityError)
    diag = getattr(exc.orig, "diag", None)
    refused_by = getattr(diag, "constraint_name", None) or type(exc.orig).__name__
    log.warning("database refused a write: %s", refused_by)
    return envelope(409, "conflict", "The change conflicts with the stored data")


async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error", exc_info=exc)
    return envelope(500, "internal_error", DEFAULT_MESSAGES[500])


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _request_validation_error)
    app.add_exception_handler(DataError, _data_error)
    app.add_exception_handler(IntegrityError, _integrity_error)
    app.add_exception_handler(Exception, _unexpected)


# ------------------------------------------------------------------------------------------ CSRF (INT-14)

STATE_CHANGING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# Sec-Fetch-Site values a browser sends for a request this origin's own pages made (or a typed URL).
TRUSTED_FETCH_SITES = frozenset({b"same-origin", b"none"})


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


def is_trusted_origin(headers: dict[bytes, bytes], allowed_origins: frozenset[bytes]) -> bool:
    """True unless a browser says the request comes from another origin.

    - `Origin` present: it must be exactly one of `allowed_origins` (no prefix or suffix matching; the
      literal `null` is never allowed).
    - `Sec-Fetch-Site` present: it must be `same-origin` or `none`. `same-site` is refused on purpose:
      every port of localhost is the same *site*, so SameSite=Lax alone would let a page on another
      localhost port send the cookie.
    A request with neither header is not from a modern browser's cross-origin fetch (curl, tests, server
    to server); it passes, and still needs a valid session cookie for anything but sign-in."""
    origin = headers.get(b"origin")
    if origin is not None and origin.strip().rstrip(b"/") not in allowed_origins:
        return False
    fetch_site = headers.get(b"sec-fetch-site")
    return fetch_site is None or fetch_site.strip().lower() in TRUSTED_FETCH_SITES


class WriteGuardMiddleware:
    """CSRF defence for every POST/PUT/PATCH/DELETE (INT-14; contracts.md section 5, "Timers and CSRF"),
    applied before any route code runs, so a refused request writes nothing and needs no session:

    1. a browser request from a foreign origin (`Origin` not allowed, or `Sec-Fetch-Site` other than
       same-origin/none), or a request repeating either header -> 403 `forbidden` (API-11d);
    2. a body that is not JSON (text/plain, forms), a body without a Content-Type, or a repeated
       Content-Type -> 415 (API-11c).

    Together with the SameSite=Lax cookie this covers bodiless no-cors POST/DELETE from a same-site page
    (another localhost port), which the media-type rule alone lets through. Pure ASGI, so WebSockets
    (which check Origin in their own handshake) and streaming are untouched."""

    def __init__(self, app: ASGIApp, allowed_origins: Iterable[str] = ()) -> None:
        self.app = app
        self.allowed_origins = frozenset(o.strip().rstrip("/").encode() for o in allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in STATE_CHANGING:
            raw = [(k.lower(), v) for k, v in scope.get("headers", [])]
            headers = dict(raw)
            names = Counter(k for k, _ in raw)
            response = None
            # A repeated header is ambiguous (which copy would a proxy or a framework honour?), so it is
            # refused rather than resolved by "last one wins".
            if (
                names[b"origin"] > 1
                or names[b"sec-fetch-site"] > 1
                or not is_trusted_origin(headers, self.allowed_origins)
            ):
                response = envelope(403, "forbidden", "Cross-origin request refused")
            elif names[b"content-type"] > 1 or not is_json_or_bodiless(headers):
                response = envelope(415, "unsupported_media_type", DEFAULT_MESSAGES[415])
            if response is not None:
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class NoStoreApiMiddleware:
    """`Cache-Control: no-store` on every /api HTTP response (security audit run-1 hardening).

    Signed-in data must never be reused from a browser or intermediary cache: browsers are shared
    through the seeded user switcher (AUTH-1), so a cached response could show one user's team data to
    the next. Pure ASGI, so WebSocket traffic passes through untouched.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not str(scope.get("path", "")).startswith("/api/"):
            await self.app(scope, receive, send)
            return

        async def send_with_no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_no_store)
