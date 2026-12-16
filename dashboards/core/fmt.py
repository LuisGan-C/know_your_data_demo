"""Number and date formatting for the UI (Mexican Spanish and English share , and . here)."""

from __future__ import annotations

import math
from datetime import date

MONTHS_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _bad(x: float | None) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def money(x: float | None, compact: bool = True) -> str:
    """$19.38 M, $908.9 K, $1,234 (MXN)."""
    if _bad(x):
        return "–"
    sign = "-" if x < 0 else ""
    a = abs(x)
    if compact and a >= 1e6:
        return f"{sign}${a / 1e6:,.2f} M"
    if compact and a >= 1e4:
        return f"{sign}${a / 1e3:,.1f} K"
    return f"{sign}${a:,.0f}"


def pct(x: float | None, digits: int = 1) -> str:
    """0.312 -> 31.2%."""
    return "–" if _bad(x) else f"{x * 100:.{digits}f}%"


def signed_pct(x: float | None, digits: int = 1) -> str:
    """Relative change: 0.111 -> +11.1%."""
    return "–" if _bad(x) else f"{x * 100:+.{digits}f}%"


def pp(x: float | None, digits: int = 1) -> str:
    """Difference of two fractions, in percentage points: 0.031 -> +3.1 pp."""
    return "–" if _bad(x) else f"{x * 100:+.{digits}f} pp"


def number(x: float | None, digits: int = 0) -> str:
    return "–" if _bad(x) else f"{x:,.{digits}f}"


def day_month_year(d: date, lang: str) -> str:
    return f"{d.day} {MONTHS_ES[d.month - 1]} {d.year}" if lang == "es" else f"{MONTHS_EN[d.month - 1]} {d.day}, {d.year}"


def by_unit(x: float | None, unit: str | None) -> str:
    """Format a metric value by its catalog unit."""
    if unit == "MXN":
        return money(x)
    if unit == "pct":
        return pct(x)
    if unit == "days":
        return number(x, 0)
    return number(x, 0)
