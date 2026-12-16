"""Page building blocks: header, stat tiles, chart cards (chart + table view + "¿Cómo se calcula?")."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd
import streamlit as st

from dashboards.core import data
from dashboards.core.charts import Chart
from dashboards.core.fmt import day_month_year
from dashboards.core.i18n import lang, t, tx
from metrics import InsightResult, Result


def page_header(title: str, subtitle: str) -> None:
    st.title(title)
    st.caption(f"{subtitle}  ·  {t('data_as_of')} {day_month_year(data.data_as_of(), lang())}")


def kpi(label: str, value: str, delta: str | None = None, *, up_is_good: bool | None = True,
        help: str | None = None) -> None:  # fmt: skip
    """Stat tile. Delta color = direction x whether up is good (None: neutral)."""
    color = "off" if up_is_good is None else ("normal" if up_is_good else "inverse")
    st.metric(label, value, delta, delta_color=color, delta_arrow="off" if up_is_good is None else "auto",
              help=help, border=True)  # fmt: skip


def show_chart(chart: Chart, key: str, alt: str) -> None:
    """Draw a chart with Streamlit's chart theme. `alt` = the takeaway, for screen readers (not the chart type)."""
    st.echarts_chart(chart.spec, height=chart.height, key=key, alt=alt)


def how_computed(results: Sequence[Result | InsightResult]) -> None:
    """The dashboard's "cómo respondí": definitions, the resolved period, and the exact SQL that ran."""
    with st.expander(t("how_computed"), icon=":material/info:"):
        seen: set[str] = set()
        for r in results:
            if isinstance(r, InsightResult):
                st.markdown(f"**{tx(r.title)}** — {tx(r.definition)}")
                if r.period is not None:
                    st.caption(f"{t('period_used')}: {r.period.label_es if lang() == 'es' else r.period.label_en}")
                queries = r.queries
            else:
                catalog = data.engine().catalog
                for m in r.query.metrics:
                    if m not in seen:
                        seen.add(m)
                        st.markdown(f"**{tx(catalog.metrics[m].label)}** — {tx(r.definitions[m])}")
                st.caption(f"{t('period_used')}: {r.period.label_es if lang() == 'es' else r.period.label_en}")
                queries = [(r.sql, r.params)]
            st.caption(t("sql_run"))
            for sql, params in queries:
                st.code(sql.strip(), language="sql")
                if params:
                    st.caption("params: " + ", ".join(str(p) for p in params))


def chart_card(title: str, chart: Chart | None, table: pd.DataFrame, results: Sequence[Result | InsightResult], *,
               key: str, alt: str, column_config: dict | None = None, caption: str | None = None) -> None:  # fmt: skip
    """A chart with its table-view twin and its definitions + SQL. `alt`: the chart's takeaway."""
    with st.container(border=True):
        st.markdown(f"**{title}**")
        if caption:
            st.caption(caption)
        if chart is None or table.empty:
            st.info(t("no_data"))
        else:
            show_chart(chart, key, alt)
        with st.expander(t("show_table"), icon=":material/table:"):
            st.dataframe(table, hide_index=True, column_config=column_config, alt=t("table_of").format(title))
        how_computed(results)


def table_card(title: str, table: pd.DataFrame, results: Sequence[Result | InsightResult], *, key: str, alt: str,
               column_config: dict | None = None, caption: str | None = None, height: int | str = "auto") -> None:  # fmt: skip
    """A card whose view is a table (a list of products or customers reads better than a chart)."""
    with st.container(border=True):
        st.markdown(f"**{title}**")
        if caption:
            st.caption(caption)
        if table.empty:
            st.info(t("no_data"))
        else:
            st.dataframe(table, hide_index=True, column_config=column_config, key=key, alt=alt, height=height)
        how_computed(results)


_FORMATS = {"MXN": "dollar", "pct": "percent", "days": "%.0f", "qty": "localized", "count": "localized"}


def table_config(columns: Sequence[str], extra: dict[str, tuple[str, str, str | None]] | None = None) -> dict:
    """st.dataframe column config: catalog labels/units for metrics and dimensions, plus `extra`
    {column: (es label, en label, unit or None)} for insight-specific columns."""
    cat = data.engine().catalog
    cfg: dict = {}
    for c in columns:
        if extra and c in extra:
            es, en, unit = extra[c]
            label = es if lang() == "es" else en
        elif c in cat.metrics:
            label, unit = tx(cat.metrics[c].label), cat.metrics[c].unit
        elif c in cat.dimensions:
            label, unit = tx(cat.dimensions[c].label), None
        else:
            continue
        cfg[c] = st.column_config.NumberColumn(label, format=_FORMATS[unit]) if unit else st.column_config.Column(label)
    return cfg


def sidebar_footer() -> None:
    st.sidebar.caption(f"{t('data_as_of')} **{day_month_year(data.data_as_of(), lang())}**")
    st.sidebar.caption(t("synthetic_note"))
