"""Margen: revenue, profit, margin and discount, and where margin is lost (I2, I3, I4, I5)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboards.core import charts, data, fmt
from dashboards.core.filters import filter_row
from dashboards.core.i18n import t, tx
from dashboards.core.widgets import chart_card, kpi, page_header, table_config

page_header(t("margin_title"), t("margin_sub"))
pk, filters = filter_row("margen", ["equipo", "vendedor", "categoria"], default_period="ytd")
period = data.resolve(pk)
catalog = data.engine().catalog

# ---------------------------------------------------------------- KPIs vs the same period last year
kpi_metrics = ["ingreso_neto", "utilidad_bruta", "margen_pct", "descuento_pct"]
compare = None if pk.get("period") == "todo" else "anio_anterior"
k = data.query(metrics=kpi_metrics, filters=filters, compare=compare, **pk)
row = k.rows.iloc[0]
vs = f" {t('compared_to')}"
delta = (lambda m, f: f(row[f"{m}_delta"]) + vs) if compare else (lambda m, f: None)  # noqa: E731
cols = st.columns(4)
with cols[0]:
    kpi(tx(catalog.metrics["ingreso_neto"].label), fmt.money(row.ingreso_neto), delta("ingreso_neto", fmt.signed_pct))
with cols[1]:
    kpi(tx(catalog.metrics["utilidad_bruta"].label), fmt.money(row.utilidad_bruta), delta("utilidad_bruta", fmt.signed_pct))
with cols[2]:
    kpi(tx(catalog.metrics["margen_pct"].label), fmt.pct(row.margen_pct), delta("margen_pct", fmt.pp))
with cols[3]:
    kpi(tx(catalog.metrics["descuento_pct"].label), fmt.pct(row.descuento_pct), delta("descuento_pct", fmt.pp),
        up_is_good=False)  # fmt: skip

# ---------------------------------------------------------------- I2: margin trend + by category
monthly = data.query(metrics=["margen_pct", "ingreso_neto"], by=["mes", "categoria"], filters=filters, **pk)
total = data.query(metrics=["margen_pct", "ingreso_neto"], by=["mes"], filters=filters, **pk)
by_cat = data.query(metrics=["margen_pct", "ingreso_neto", "utilidad_bruta"], by=["categoria"], filters=filters,
                    sort="margen_pct", **pk)  # fmt: skip
cats = by_cat.rows.loc[by_cat.rows["ingreso_neto"].fillna(0) > 0, "categoria"].tolist()
n_months = total.rows["mes"].nunique()
worst = None
trend = None
if n_months >= 2 and cats:
    trend = data.insight("margin_trend", grain="mes", by="categoria", period=period, filters=filters)
    worst = trend.summary["worst"] if not trend.rows.empty else None

left, right = st.columns([3, 2])
with left:
    pick = st.selectbox(t("highlight_category"), cats, index=cats.index(worst) if worst in cats else 0,
                        key="margen_highlight") if cats else None  # fmt: skip
    lines = monthly.rows[monthly.rows["ingreso_neto"].fillna(0) > 0]
    chart = alt = None
    if n_months >= 2:
        chart = charts.emphasis_lines(lines, "mes", "margen_pct", "categoria", highlight=pick, total=total.rows,
                                      names={"highlight": pick or "", "total": t("total"), "others": t("others")})  # fmt: skip
        picked = lines[lines["categoria"] == pick].sort_values("mes")
        alt = t("alt_margin_month").format(
            cat=pick, last=fmt.pct(picked["margen_pct"].iloc[-1]) if not picked.empty else "–",
            total=fmt.pct(total.rows.sort_values("mes")["margen_pct"].iloc[-1]))  # fmt: skip
    chart_card(t("margin_by_month"), chart, total.rows, [monthly, total] + ([trend] if trend else []),
               key="margen_trend", alt=alt or t("margin_by_month"), column_config=table_config(total.rows.columns),
               caption=None if n_months >= 2 else t("trend_needs_months"))  # fmt: skip
with right:
    r = by_cat.rows[by_cat.rows["ingreso_neto"].fillna(0) > 0]
    chart = charts.hbar(r["categoria"], r["margen_pct"], [fmt.pct(v) for v in r["margen_pct"]], highlight=pick,
                        hover=[f"{fmt.pct(m)} · {fmt.money(v)}" for m, v in zip(r["margen_pct"], r["ingreso_neto"])],
                        percent=True)  # fmt: skip
    alt = t("margin_by_category")
    if not r.empty:
        low, high = r.loc[r["margen_pct"].idxmin()], r.loc[r["margen_pct"].idxmax()]
        alt = t("alt_margin_cat").format(low=low.categoria, lowv=fmt.pct(low.margen_pct), high=high.categoria,
                                         highv=fmt.pct(high.margen_pct))  # fmt: skip
    chart_card(t("margin_by_category"), chart, r, [by_cat], key="margen_cat", alt=alt,
               column_config=table_config(r.columns))  # fmt: skip

# ---------------------------------------------------------------- I5: discount and margin by salesperson
sp = data.query(metrics=["ingreso_neto", "descuento_pct", "margen_pct"], by=["vendedor"], filters=filters, **pk)
s = sp.rows[sp.rows["ingreso_neto"].fillna(0) != 0]
top = s.sort_values("descuento_pct", ascending=False)["vendedor"].iloc[0] if not s.empty else None
hover = [f"{fmt.money(v)} · {tx(catalog.metrics['descuento_pct'].label)} {fmt.pct(d)} · "
         f"{tx(catalog.metrics['margen_pct'].label)} {fmt.pct(m)}"
         for v, d, m in zip(s["ingreso_neto"], s["descuento_pct"], s["margen_pct"])]  # fmt: skip
alt_disc, alt_sp = t("discount_by_sp"), t("margin_by_sp")
if not s.empty:
    most, least = s.loc[s["descuento_pct"].idxmax()], s.loc[s["margen_pct"].idxmin()]
    alt_disc = t("alt_discount_sp").format(name=most.vendedor, v=fmt.pct(most.descuento_pct))
    alt_sp = t("alt_margin_sp").format(name=least.vendedor, v=fmt.pct(least.margen_pct))
c1, c2 = st.columns(2)
with c1:
    chart = charts.hbar(s["vendedor"], s["descuento_pct"], [fmt.pct(v) for v in s["descuento_pct"]], highlight=top,
                        hover=hover, percent=True)  # fmt: skip
    chart_card(t("discount_by_sp"), chart, s, [sp], key="margen_disc", alt=alt_disc,
               column_config=table_config(s.columns))  # fmt: skip
with c2:
    chart = charts.hbar(s["vendedor"], s["margen_pct"], [fmt.pct(v) for v in s["margen_pct"]], highlight=top,
                        hover=hover, percent=True)  # fmt: skip
    chart_card(t("margin_by_sp"), chart, s, [sp], key="margen_sp", alt=alt_sp, column_config=table_config(s.columns))

# ---------------------------------------------------------------- I3 Pareto + I4 products sold at a loss
c1, c2 = st.columns(2)
with c1:
    par = data.insight("pareto_products", period=period, filters=filters)
    # Products with sales, and some positive profit to rank them by (else: "no data").
    n = par.summary["n_products"] if pd.notna(par.summary["top_share"]) else 0
    chart = charts.pareto(par.rows, par.summary["n_top"] / n, par.summary["top_share"], x_title=t("pareto_x"),
                          y_title=t("pareto_y"), label=f"20% → {fmt.pct(par.summary['top_share'])}") if n else None  # fmt: skip
    cols_ = ["rank", "codigo", "producto", "categoria", "ingreso_neto", "utilidad_bruta", "participacion_acumulada"]
    chart_card(t("pareto_title"), chart, par.rows[cols_] if n else par.rows, [par], key="margen_pareto",
               alt=tx(par.headline), caption=tx(par.headline) if n else None,
               column_config=table_config(cols_, {
                   "rank": ("#", "#", "count"), "codigo": ("Código", "Code", None),
                   "producto": ("Producto", "Product", None), "categoria": ("Categoría", "Category", None),
                   "participacion_acumulada": ("% acumulado", "Cumulative %", "pct")}))  # fmt: skip
with c2:
    neg = data.insight("negative_margin_products", period=period, filters=filters)
    rows = neg.rows.head(10)
    chart = charts.hbar([p if len(p) <= 30 else p[:29] + "…" for p in rows["producto"]], rows["utilidad_bruta"],
                        [fmt.money(v) for v in rows["utilidad_bruta"]],
                        hover=[f"{c} · {fmt.pct(m)} · {n_} {t('lines_at_loss')}" for c, m, n_ in
                               zip(rows["codigo"], rows["margen_pct"], rows["lineas_con_perdida"])]) if not rows.empty else None  # fmt: skip
    chart_card(t("loss_products"), chart, neg.rows, [neg], key="margen_loss", alt=tx(neg.headline),
               caption=tx(neg.headline),
               column_config=table_config(neg.rows.columns, {
                   "codigo": ("Código", "Code", None), "producto": ("Producto", "Product", None),
                   "categoria": ("Categoría", "Category", None), "cantidad": ("Unidades", "Units", "qty"),
                   "lineas_con_perdida": ("Renglones con pérdida", "Lines at a loss", "count")}))  # fmt: skip
