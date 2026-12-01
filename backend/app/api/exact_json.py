"""Responses that write Decimal values as exact JSON numbers (contracts.md section 1, "Scores").

Scores and goal values are numeric(16,4) in the database. Pydantic writes a Decimal as a JSON *string*, and
a float cannot hold every such value (999999999999.0003 has 16 significant digits; the nearest float prints
as ...0002). So the Scorecard routes dump their response model in Python mode (Decimals kept) and render
it here: a Decimal becomes its exact decimal text, trailing zeros dropped but always with a fractional
part, so `3.0000` -> `3.0`, `4.5000` -> `4.5`, `999999999999.0003` -> `999999999999.0003`.

Only plain JSON data reaches this renderer (dict, list, str, int, float, bool, None, Decimal); anything else
is a programming error and raises TypeError.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel


def decimal_text(value: Decimal) -> str:
    if not value.is_finite():
        raise ValueError(f"not a finite number: {value}")
    text = format(value.normalize(), "f")
    return text if "." in text else text + ".0"


def _encode(value: Any, out: list[str]) -> None:
    if value is None or isinstance(value, bool | int | float | str):
        out.append(json.dumps(value, ensure_ascii=False, allow_nan=False))
    elif isinstance(value, Decimal):
        out.append(decimal_text(value))
    elif isinstance(value, dict):
        out.append("{")
        for k, (key, item) in enumerate(value.items()):
            if not isinstance(key, str):
                raise TypeError(f"JSON object keys must be strings, got {type(key).__name__}")
            if k:
                out.append(",")
            out.append(json.dumps(key, ensure_ascii=False))
            out.append(":")
            _encode(item, out)
        out.append("}")
    elif isinstance(value, list | tuple):
        out.append("[")
        for k, item in enumerate(value):
            if k:
                out.append(",")
            _encode(item, out)
        out.append("]")
    else:
        raise TypeError(f"cannot render {type(value).__name__} as JSON")


def dumps(value: Any) -> str:
    out: list[str] = []
    _encode(value, out)
    return "".join(out)


class ExactJSONResponse(JSONResponse):
    def render(self, content: Any) -> bytes:
        return dumps(content).encode("utf-8")


def exact_response(model: BaseModel, status_code: int = 200) -> ExactJSONResponse:
    """`model` as JSON with its Decimal fields written exactly (see the module docstring)."""
    return ExactJSONResponse(model.model_dump(mode="python"), status_code=status_code)


def exact_error_response(status_code: int, code: str, message: str, details: Any) -> ExactJSONResponse:
    """The error envelope (app/errors.py, contracts.md section 1) for `details` that carry Decimals, which
    the generic handler would turn into floats (e.g. a stale score's current cell, INT-21)."""
    return ExactJSONResponse(
        {"error": {"code": code, "message": message, "details": details}}, status_code=status_code
    )
