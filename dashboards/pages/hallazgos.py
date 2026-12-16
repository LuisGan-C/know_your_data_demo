"""Hallazgos (landing): the headline KPIs and the nine planted findings, each with a small chart."""

from __future__ import annotations

import streamlit as st

from dashboards.core import charts, data, fmt, nav
from dashboards.core.charts import Chart
from dashboards.core.i18n import lang, t, tx
from dashboards.core.theme import palette
from dashboards.core.widgets import how_computed, kpi, page_header, show_chart, table_config

MONTH_ABBR = {"es": fmt.MONTHS_ES, "en": fmt.MONTHS_EN}

page_header(t("findings_title"), t("findings_sub"))
p = palette()

# ---------------------------------------------------------------- KPI row
ytd = data.query(metrics=["ingreso_neto", "margen_pct"], period="ytd", compare="anio_anterior")
ar = data.query(metrics=["cxc_vencido", "cxc_saldo", "dso"])
dead = data.insight("dead_stock")
k = ytd.rows.iloc[0]
a = ar.rows.iloc[0]
c1, c2, c3, c4 = st.columns(4)
with c1:
    kpi(t("kpi_revenue_ytd"), fmt.money(k.ingreso_neto), f"{fmt.signed_pct(k.ingreso_neto_delta)} {t('compared_to')}")
with c2:
    kpi(t("kpi_margin_ytd"), fmt.pct(k.margen_pct), f"{fmt.pp(k.margen_pct_delta)} {t('compared_to')}")
with c3:
    kpi(t("kpi_overdue"), fmt.money(a.cxc_vencido), f"{t('dso_short')} {a.dso:.0f} {t('days')}", up_is_good=None,
        help=f"{fmt.pct(a.cxc_vencido / a.cxc_saldo, 0)} / {fmt.money(a.cxc_saldo)}")  # fmt: skip
with c4:
    kpi(t("kpi_dead_stock"), fmt.money(dead.summary["value"]),
        f"{fmt.pct(dead.summary['share_of_inventory'], 0)} {t('of_inventory')}", up_is_good=None)  # fmt: skip


# ---------------------------------------------------------------- the nine cards
def card(result, slug: str | None, chart_fn, key: str) -> None:
    """Headline, mini chart (alt = the headline: the chart's takeaway), how-computed panel, link."""
    with st.container(border=True):
        st.caption(f"{result.insight} · {tx(result.title)}")
        st.markdown(tx(result.headline))
        chart = chart_fn(key)
        if chart is not None:
            show_chart(chart, key, alt=tx(result.headline))
        how_computed([result])
        if slug:
            nav.link(slug)


def i1(key: str) -> Chart:
    rows = s1.rows.sort_values("mes_num")
    top = set(s1.summary["strongest_months"])
    return charts.columns(
        [MONTH_ABBR[lang()][m - 1] for m in rows["mes_num"]], rows["ingreso_promedio"],
        colors=[p.series[0] if m in top else p.deemph for m in rows["mes"]],
        hover=[fmt.money(v) for v in rows["ingreso_promedio"]], height=170, compact=True)  # fmt: skip


def i2(key: str) -> Chart:
    series = s2.summary["series"]
    total = data.query(metrics=["margen_pct"], by=["trimestre"], period="todo").rows
    return charts.emphasis_lines(
        series, "trimestre", "margen_pct", "categoria", highlight=s2.summary["worst"], total=total,
        names={"highlight": s2.summary["worst"], "total": t("total"), "others": t("others")},
        height=190, compact=True)  # fmt: skip


def i3(key: str) -> Chart:
    n, share = s3.summary["n_products"], s3.summary["top_share"]
    return charts.pareto(s3.rows, s3.summary["n_top"] / n, share, label=f"20% → {fmt.pct(share)}", height=170,
                         compact=True)  # fmt: skip


def i4(key: str) -> Chart:
    rows = s4.rows.head(5)
    return charts.hbar([_short(x) for x in rows["producto"]], rows["utilidad_bruta"],
                       [fmt.money(v) for v in rows["utilidad_bruta"]], compact=True)  # fmt: skip


def i5(key: str) -> Chart:
    rows = s5.rows
    return charts.hbar(rows["vendedor"], rows["descuento_pct"], [fmt.pct(v) for v in rows["descuento_pct"]],
                       highlight=s5.summary["top_discounter"], compact=True)  # fmt: skip


def i6(key: str) -> Chart:
    aging = s6.summary["aging"]
    return charts.columns(list(aging), list(aging.values()), colors=p.stock_ramp,
                          text=[fmt.money(v) for v in aging.values()], height=170, compact=True)  # fmt: skip


def i7(key: str) -> Chart:
    b = s7.summary["buckets"]
    return charts.columns(list(b), list(b.values()), colors=p.ar_ramp, text=[fmt.money(v) for v in b.values()],
                          height=170, compact=True)  # fmt: skip


def i8(key: str) -> None:
    """A short list reads better than a chart: the table is the card's view."""
    rows = s8.rows[["cliente", "ultima_factura", "ingreso_previo"]]
    st.dataframe(rows, hide_index=True, key=key, alt=tx(s8.headline), column_config=table_config(rows.columns, {
        "cliente": ("Cliente", "Customer", None), "ultima_factura": ("Última factura", "Last invoice", None),
        "ingreso_previo": ("Venta 180 días previos", "Sales, prior 180 days", "MXN")}))  # fmt: skip


def i9(key: str) -> Chart:
    rows = s9.rows
    return charts.hbar(rows["vendedor"], rows["proyeccion_pct"], [fmt.pct(v, 0) for v in rows["proyeccion_pct"]],
                       reference=1.0, compact=True)  # fmt: skip


def _short(name: str, n: int = 26) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


s1 = data.insight("seasonality_yoy")
s2 = data.insight("margin_trend")
s3 = data.insight("pareto_products")
s4 = data.insight("negative_margin_products")
s5 = data.insight("discount_by_salesperson")
s6 = dead
s7 = data.insight("ar_aging")
s8 = data.insight("churned_customers")
s9 = data.insight("sales_pacing")

grid = [(s1, None, i1), (s2, "margen", i2), (s3, "margen", i3),
        (s4, "margen", i4), (s5, "margen", i5), (s6, "inventario", i6),
        (s7, "cobranza", i7), (s8, "cobranza", i8), (s9, "avance_meta", i9)]  # fmt: skip
for row in range(0, len(grid), 3):
    for col, (result, slug, fn) in zip(st.columns(3), grid[row:row + 3]):
        with col:
            card(result, slug, fn, key=f"card_{result.insight}_{row}")
