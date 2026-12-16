"""Named periods, resolved against the data date (gold.meta_freshness.data_as_of).

Never against the wall clock: a published gold file must give the same answer to
"este mes" on any day it is opened. Rolling periods count days: `ultimos_3m` is the
90 days ending on the data date (the answer key's definition for DSO and negative
margin), `ultimos_12m` the 365 days.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal, get_args

PeriodKey = Literal[
    "mes_actual", "mes_anterior", "trimestre_actual", "trimestre_anterior",
    "ytd", "anio_anterior", "ultimos_3m", "ultimos_12m", "todo",
]  # fmt: skip
CompareKey = Literal["periodo_anterior", "anio_anterior"]
PERIOD_KEYS: tuple[str, ...] = get_args(PeriodKey)

PERIOD_NAMES = {  # (es, en) display names
    "mes_actual": ("Mes actual", "This month"),
    "mes_anterior": ("Mes anterior", "Last month"),
    "trimestre_actual": ("Trimestre actual", "This quarter"),
    "trimestre_anterior": ("Trimestre anterior", "Last quarter"),
    "ytd": ("Año a la fecha", "Year to date"),
    "anio_anterior": ("Año anterior", "Last year"),
    "ultimos_3m": ("Últimos 3 meses", "Last 3 months"),
    "ultimos_12m": ("Últimos 12 meses", "Last 12 months"),
    "todo": ("Todo el historial", "All history"),
    "rango": ("Rango", "Range"),
}
_MONTHS_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
_MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
# How far back "periodo_anterior" goes for calendar periods (months); rolling ones shift by their length.
_PREVIOUS_MONTHS = {"mes_actual": 1, "mes_anterior": 1, "trimestre_actual": 3, "trimestre_anterior": 3,
                    "ytd": 12, "anio_anterior": 12}  # fmt: skip


@dataclass(frozen=True)
class Period:
    key: str  # a PeriodKey, or "rango" for a custom range
    start: date
    end: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def label_es(self) -> str:
        fmt = lambda d: f"{d.day} {_MONTHS_ES[d.month - 1]} {d.year}"  # noqa: E731
        return f"{PERIOD_NAMES[self.key][0]} ({fmt(self.start)} – {fmt(self.end)})"

    @property
    def label_en(self) -> str:
        fmt = lambda d: f"{_MONTHS_EN[d.month - 1]} {d.day}, {d.year}"  # noqa: E731
        return f"{PERIOD_NAMES[self.key][1]} ({fmt(self.start)} – {fmt(self.end)})"


def _month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def add_months(d: date, months: int) -> date:
    """Shift by whole months, clamping the day (Mar 31 - 1 month = Feb 28)."""
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def _quarter_start(d: date) -> date:
    return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)


def resolve_period(key: str, as_of: date, history_start: date) -> Period:
    """Turn a period name into dates, relative to the data date."""
    month_start = as_of.replace(day=1)
    q_start = _quarter_start(as_of)
    ranges = {
        "mes_actual": (month_start, as_of),
        "mes_anterior": (add_months(month_start, -1), month_start - timedelta(days=1)),
        "trimestre_actual": (q_start, as_of),
        "trimestre_anterior": (add_months(q_start, -3), q_start - timedelta(days=1)),
        "ytd": (date(as_of.year, 1, 1), as_of),
        "anio_anterior": (date(as_of.year - 1, 1, 1), date(as_of.year - 1, 12, 31)),
        "ultimos_3m": (as_of - timedelta(days=89), as_of),
        "ultimos_12m": (as_of - timedelta(days=364), as_of),
        "todo": (history_start, as_of),
    }
    if key not in ranges:
        raise ValueError(f"Unknown period {key!r}; use one of {', '.join(PERIOD_KEYS)}")
    return Period(key, *ranges[key])


def custom_period(start: date, end: date) -> Period:
    if start > end:
        raise ValueError(f"Period start {start} is after its end {end}")
    return Period("rango", start, end)


def _shift_months(p: Period, months: int) -> Period:
    """Shift by months; an end that is a month end stays a month end (Nov 30 -> Oct 31)."""
    end = add_months(p.end, -months)
    if p.end == _month_end(p.end):
        end = _month_end(end)
    return Period(p.key, add_months(p.start, -months), end)


def comparison_period(p: Period, how: str) -> Period:
    """The period to compare against: the previous period of the same kind, or a year earlier."""
    if p.key == "todo":
        raise ValueError("'todo' (all history) has no comparison period")
    if how == "anio_anterior":
        return _shift_months(p, 12)
    if how != "periodo_anterior":
        raise ValueError(f"Unknown comparison {how!r}")
    if p.key in _PREVIOUS_MONTHS:
        return _shift_months(p, _PREVIOUS_MONTHS[p.key])
    shift = timedelta(days=p.days)
    return Period(p.key, p.start - shift, p.end - shift)
