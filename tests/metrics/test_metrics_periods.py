"""Period resolution against the data date (2026-12-08, the demo's), never the wall clock."""

from __future__ import annotations

from datetime import date

import pytest

from metrics.periods import add_months, comparison_period, custom_period, resolve_period

AS_OF = date(2026, 12, 8)
START = date(2025, 1, 2)


@pytest.mark.parametrize(("key", "start", "end"), [
    ("mes_actual", date(2026, 12, 1), AS_OF),
    ("mes_anterior", date(2026, 11, 1), date(2026, 11, 30)),
    ("trimestre_actual", date(2026, 10, 1), AS_OF),
    ("trimestre_anterior", date(2026, 7, 1), date(2026, 9, 30)),
    ("ytd", date(2026, 1, 1), AS_OF),
    ("anio_anterior", date(2025, 1, 1), date(2025, 12, 31)),
    ("ultimos_3m", date(2026, 9, 10), AS_OF),
    ("ultimos_12m", date(2025, 12, 9), AS_OF),
    ("todo", START, AS_OF),
])  # fmt: skip
def test_resolve(key, start, end) -> None:
    p = resolve_period(key, AS_OF, START)
    assert (p.start, p.end) == (start, end)


def test_rolling_windows_have_exact_lengths() -> None:
    assert resolve_period("ultimos_3m", AS_OF, START).days == 90
    assert resolve_period("ultimos_12m", AS_OF, START).days == 365


@pytest.mark.parametrize(("key", "how", "start", "end"), [
    ("mes_actual", "periodo_anterior", date(2026, 11, 1), date(2026, 11, 8)),
    ("mes_anterior", "periodo_anterior", date(2026, 10, 1), date(2026, 10, 31)),
    ("trimestre_anterior", "periodo_anterior", date(2026, 4, 1), date(2026, 6, 30)),
    ("ytd", "anio_anterior", date(2025, 1, 1), date(2025, 12, 8)),
    ("ytd", "periodo_anterior", date(2025, 1, 1), date(2025, 12, 8)),
    ("ultimos_3m", "periodo_anterior", date(2026, 6, 12), date(2026, 9, 9)),
    ("mes_anterior", "anio_anterior", date(2025, 11, 1), date(2025, 11, 30)),
])  # fmt: skip
def test_comparison(key, how, start, end) -> None:
    c = comparison_period(resolve_period(key, AS_OF, START), how)
    assert (c.start, c.end) == (start, end)


def test_month_arithmetic_clamps_and_keeps_month_ends() -> None:
    assert add_months(date(2026, 3, 31), -1) == date(2026, 2, 28)
    feb = custom_period(date(2026, 2, 1), date(2026, 2, 28))
    assert comparison_period(feb, "anio_anterior").end == date(2025, 2, 28)
    mar = resolve_period("mes_anterior", date(2026, 4, 10), START)
    assert (comparison_period(mar, "periodo_anterior").start, comparison_period(mar, "periodo_anterior").end) == (
        date(2026, 2, 1), date(2026, 2, 28))  # fmt: skip


def test_errors_and_labels() -> None:
    with pytest.raises(ValueError):
        custom_period(date(2026, 2, 1), date(2026, 1, 1))
    with pytest.raises(ValueError):
        resolve_period("esta_semana", AS_OF, START)
    with pytest.raises(ValueError):
        comparison_period(resolve_period("todo", AS_OF, START), "anio_anterior")
    p = resolve_period("mes_actual", AS_OF, START)
    assert p.label_es == "Mes actual (1 dic 2026 – 8 dic 2026)"
    assert p.label_en == "This month (Dec 1, 2026 – Dec 8, 2026)"
