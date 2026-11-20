"""Half-up rounding (docs/requirements.md section 2): 12.5 -> 13, 8.25 -> 8.3.

Python's round() is banker's rounding and floats cannot represent 8.25's neighbours exactly, so
neither is used. Decimal values go through `quantize(ROUND_HALF_UP)`; ratios of integers are rounded
with exact integer arithmetic so no intermediate division can land on the wrong side of a half.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, localcontext


def _check_places(places: int) -> None:
    if isinstance(places, bool) or not isinstance(places, int):
        raise TypeError("places must be an int")
    if places < 0:
        raise ValueError("places must be >= 0")


def _check_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")


def round_half_up(value: Decimal | int | str, places: int = 0) -> Decimal:
    """Round to exactly `places` decimals, ties away from zero: round_half_up(8, 1) == Decimal("8.0").

    Floats (and bools) are rejected with TypeError: 8.25 as a float is 8.2499999..., so a float must
    never reach this function.
    """
    _check_places(places)
    if isinstance(value, bool) or not isinstance(value, Decimal | int | str):
        raise TypeError(f"round_half_up takes Decimal, int or str, not {type(value).__name__}")
    number = value if isinstance(value, Decimal) else Decimal(value)
    if not number.is_finite():
        raise ValueError("cannot round a non-finite value")
    exponent = Decimal((0, (1,), -places))
    with localcontext() as ctx:
        # Enough precision for the integer digits plus `places`, so quantize never overflows.
        ctx.prec = max(ctx.prec, number.adjusted() + places + 2)
        return number.quantize(exponent, rounding=ROUND_HALF_UP)


def round_ratio_half_up(numerator: int, denominator: int, places: int = 0) -> Decimal:
    """numerator / denominator rounded half up to exactly `places` decimals, computed exactly."""
    _check_int("numerator", numerator)
    _check_int("denominator", denominator)
    _check_places(places)
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    scaled = abs(numerator) * 10**places
    # floor(scaled / denominator + 1/2) in integers: a tie rounds up (away from zero).
    magnitude = (2 * scaled + denominator) // (2 * denominator)
    signed = -magnitude if numerator < 0 else magnitude
    # Build signed * 10**-places from its digits: exact at any size (scaleb would round to the
    # context's 28 significant digits).
    digits = tuple(int(c) for c in str(abs(signed)))
    return round_half_up(Decimal((1 if signed < 0 else 0, digits, -places)), places)


def percent(numerator: int, denominator: int) -> int:
    """Whole percent, half up: percent(1, 8) == 13. A non-positive denominator raises ValueError."""
    _check_int("numerator", numerator)
    _check_int("denominator", denominator)
    return int(round_ratio_half_up(100 * numerator, denominator))
