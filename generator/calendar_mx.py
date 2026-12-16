"""Mexican business calendar: official rest days (LFT art. 74) and Holy Week.

Working days are Monday-Saturday except these holidays, which is how most
Mexican distributors operate.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import cache


def _easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _nth_monday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (0 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


@cache
def holidays(year: int) -> frozenset[date]:
    easter = _easter(year)
    return frozenset({
        date(year, 1, 1),
        _nth_monday(year, 2, 1),   # Constitution Day
        _nth_monday(year, 3, 3),   # Benito Juárez
        easter - timedelta(days=3),  # Holy Thursday
        easter - timedelta(days=2),  # Good Friday
        date(year, 5, 1),
        date(year, 9, 16),
        _nth_monday(year, 11, 3),  # Revolution Day
        date(year, 12, 25),
    })  # fmt: skip


def is_working_day(d: date) -> bool:
    return d.weekday() != 6 and d not in holidays(d.year)


def next_working_day(d: date) -> date:
    """d itself if it is a working day, otherwise the next one."""
    while not is_working_day(d):
        d += timedelta(days=1)
    return d


def working_days(start: date, end: date) -> list[date]:
    """All working days in [start, end]."""
    out, d = [], start
    while d <= end:
        if is_working_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out
