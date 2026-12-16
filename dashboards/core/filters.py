"""One filter row above everything it scopes: period + the page's dimensions.

Returns the period as Query keyword arguments ({"period": ...} or {"start", "end"}) and
the dimension filters as {dimension: [values]}; empty selections mean "all".
"""

from __future__ import annotations

from functools import partial
from typing import Any

import streamlit as st

from dashboards.core import data
from dashboards.core.i18n import STRINGS, lang, t, tx
from metrics.periods import PERIOD_NAMES

PRESETS = ["ytd", "mes_actual", "mes_anterior", "trimestre_actual", "trimestre_anterior", "ultimos_3m",
           "ultimos_12m", "anio_anterior", "todo", "rango"]  # fmt: skip


def _period_label(key: str, language: str) -> str:
    es, en = STRINGS["custom_range"] if key == "rango" else PERIOD_NAMES[key]
    return es if language == "es" else en


def period_filter(page: str, default: str = "ytd") -> dict[str, Any]:
    # The language is bound now: Streamlit may call format_func outside this run (AppTest does).
    choice = st.selectbox(t("period"), PRESETS, index=PRESETS.index(default),
                          format_func=partial(_period_label, language=lang()), key=f"{page}_period")  # fmt: skip
    if choice != "rango":
        return {"period": choice}
    p = data.resolve({"period": default})
    picked = st.date_input(t("date_range"), value=(p.start, p.end), min_value=data.history_start(),
                           max_value=data.data_as_of(), key=f"{page}_range", format="DD/MM/YYYY")  # fmt: skip
    if isinstance(picked, tuple) and len(picked) == 2:
        return {"start": picked[0], "end": picked[1]}
    return {"period": default}  # range half-picked: keep the default until the second date is chosen


def filter_row(page: str, dims: list[str], default_period: str | None = "ytd",
               values_metric: str = "ingreso_neto") -> tuple[dict[str, Any], dict[str, list[str]]]:  # fmt: skip
    """`default_period=None`: no period selector (balances and snapshots at the data date); the
    period kwargs come back empty. `values_metric`: list only dimension values where it is non-zero."""
    catalog = data.engine().catalog
    period_kwargs: dict[str, Any] = {}
    if default_period is None:  # same column widths as the other pages; the last column stays empty
        cols = st.columns([1] * len(dims) + [1.3])
    else:
        cols = st.columns([1.3] + [1] * len(dims))
        with cols[0]:
            period_kwargs = period_filter(page, default_period)
        cols = cols[1:]
    filters: dict[str, list[str]] = {}
    for dim, col in zip(dims, cols):
        with col:
            picked = st.multiselect(tx(catalog.dimensions[dim].label), data.dimension_values(dim, values_metric),
                                    key=f"{page}_{dim}", placeholder=t("all"))  # fmt: skip
        if picked:
            filters[dim] = picked
    return period_kwargs, filters
