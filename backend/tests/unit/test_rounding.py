"""Half-up rounding helpers. RT-20 and extras.

Contract: docs/contracts.md section 2, app/domain/rounding.py. Python's round() is banker's rounding
(round(12.5) == 12, round(Decimal("8.25"), 1) == Decimal("8.2")), which every case below rejects.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.rounding import percent, round_half_up

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------- RT-20: the brief's examples


@pytest.mark.parametrize(
    ("value", "places", "expected"),
    [
        (Decimal("12.5"), 0, "13"),  # r2 progress 1/8
        (Decimal("8.25"), 1, "8.3"),  # mt2 rating 33/4
        (Decimal("0.5"), 0, "1"),
        (Decimal("2.5"), 0, "3"),  # banker's gives 2
        (Decimal("1.5"), 0, "2"),
        (Decimal("3.5"), 0, "4"),
        (Decimal("9.25"), 1, "9.3"),  # banker's gives 9.2
        (Decimal("1.75"), 1, "1.8"),
        (Decimal("66.665"), 2, "66.67"),
    ],
    ids=["12.5", "8.25", "0.5", "2.5", "1.5", "3.5", "9.25", "1.75", "66.665"],
)
def test_RT_20_round_half_up_not_bankers(value: Decimal, places: int, expected: str) -> None:
    result = round_half_up(value, places)
    assert isinstance(result, Decimal)
    assert result == Decimal(expected)
    assert str(result) == expected, "result must be quantized to exactly `places` decimals"


@pytest.mark.parametrize(
    ("value", "places", "expected"),
    [
        (Decimal("12.4999"), 0, "12"),
        (Decimal("8.2499"), 1, "8.2"),
        (Decimal("8.2501"), 1, "8.3"),
        (Decimal("12.5000001"), 0, "13"),
        (Decimal("8"), 1, "8.0"),  # mt1 rating 24/3 -> "8.0", one decimal
        (Decimal("0"), 0, "0"),
        (Decimal("100"), 0, "100"),
    ],
)
def test_RT_20b_round_half_up_just_below_and_above_half(value: Decimal, places: int, expected: str) -> None:
    result = round_half_up(value, places)
    assert result == Decimal(expected)
    assert str(result) == expected


@pytest.mark.parametrize(
    ("value", "places", "expected"),
    [
        (13, 0, "13"),
        ("12.5", 0, "13"),
        ("8.25", 1, "8.3"),
        (8, 1, "8.0"),
    ],
    ids=["int", "str-12.5", "str-8.25", "int-one-place"],
)
def test_RT_20c_round_half_up_accepts_int_and_str(value: int | str, places: int, expected: str) -> None:
    result = round_half_up(value, places)
    assert isinstance(result, Decimal)
    assert str(result) == expected


def test_RT_20c_round_half_up_default_places_is_zero() -> None:
    assert str(round_half_up(Decimal("12.5"))) == "13"


@pytest.mark.parametrize(("value", "places"), [(12.5, 0), (8.25, 1), (0.5, 0)])
def test_RT_20d_round_half_up_rejects_float(value: float, places: int) -> None:
    # 8.25 as a float is 8.2499999999999...: floats must never reach the rounding helper.
    with pytest.raises(TypeError):
        round_half_up(value, places)  # type: ignore[arg-type]


# ---------------------------------------------------------------- percent(): RULE-2 and RULE-5 percentages


@pytest.mark.parametrize(
    ("num", "den", "expected"),
    [
        (1, 8, 13),  # 12.5 -> 13 (r2)
        (1, 3, 33),  # r1
        (2, 3, 67),  # week Oct 26
        (9, 10, 90),  # week Nov 2
        (8, 9, 89),
        (26, 29, 90),  # 89.655...
        (1, 200, 1),  # 0.5 -> 1
        (1, 400, 0),  # 0.25 -> 0
        (3, 8, 38),  # 37.5 -> 38 (banker's also 38; paired with the next)
        (5, 8, 63),  # 62.5 -> 63 (banker's gives 62)
        (0, 5, 0),
        (5, 5, 100),
    ],
)
def test_RT_20e_percent_is_whole_number_half_up(num: int, den: int, expected: int) -> None:
    result = percent(num, den)
    assert type(result) is int
    assert result == expected


@pytest.mark.parametrize("den", [0, -1])
def test_RT_20f_percent_rejects_non_positive_denominator(den: int) -> None:
    with pytest.raises(ValueError):
        percent(1, den)
    with pytest.raises(ValueError):
        percent(0, den)
