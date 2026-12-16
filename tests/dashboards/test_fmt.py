"""UI number and date formats (dashboards/core/fmt.py)."""

from __future__ import annotations

from datetime import date

import pytest

from dashboards.core import fmt


@pytest.mark.parametrize(("x", "expected"), [
    (19_382_757.98, "$19.38 M"), (1_000_000, "$1.00 M"), (908_900, "$908.9 K"), (10_000, "$10.0 K"),
    (9_999, "$9,999"), (1234.4, "$1,234"), (0, "$0"), (-126_313, "-$126.3 K"), (-5, "-$5"),
])  # fmt: skip
def test_money(x: float, expected: str) -> None:
    assert fmt.money(x) == expected


def test_money_not_compact() -> None:
    assert fmt.money(19_382_757.98, compact=False) == "$19,382,758"


@pytest.mark.parametrize("f", [fmt.money, fmt.pct, fmt.signed_pct, fmt.pp, fmt.number])
@pytest.mark.parametrize("missing", [None, float("nan")])
def test_missing_values_show_a_dash(f, missing) -> None:
    assert f(missing) == "–"


def test_percentages_and_points() -> None:
    assert fmt.pct(0.312) == "31.2%"
    assert fmt.pct(0.3149, 0) == "31%"
    assert fmt.signed_pct(0.111) == "+11.1%"
    assert fmt.signed_pct(-0.05) == "-5.0%"
    assert fmt.pp(0.031) == "+3.1 pp"
    assert fmt.pp(-0.081) == "-8.1 pp"


def test_number() -> None:
    assert fmt.number(1234.4) == "1,234"
    assert fmt.number(1234.56, 1) == "1,234.6"


def test_dates() -> None:
    assert fmt.day_month_year(date(2026, 12, 8), "es") == "8 dic 2026"
    assert fmt.day_month_year(date(2026, 12, 8), "en") == "Dec 8, 2026"


def test_by_unit() -> None:
    assert fmt.by_unit(1_500_000, "MXN") == "$1.50 M"
    assert fmt.by_unit(0.25, "pct") == "25.0%"
    assert fmt.by_unit(51.5, "days") == "52"
    assert fmt.by_unit(1234, None) == "1,234"
