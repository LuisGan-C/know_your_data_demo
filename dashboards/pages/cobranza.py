"""Cobranza: the receivables balance and its age (I7), who pays late (I7), and who stopped buying (I8).

Receivables are a balance at the data date, so the page has no period selector: every figure is
read at `data_as_of`. Amounts include IVA (revenue elsewhere doesn't), and the page says so.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboards.core import charts, data, fmt
from dashboards.core.filters import filter_row
from dashboards.core.i18n import t, tx
from dashboards.core.theme import palette
from dashboards.core.widgets import chart_card, kpi, page_header, table_card, table_config
from metrics.insights import AR_BUCKETS

page_header(t("collections_title"), t("collections_sub"))
_, filters = filter_row("cobranza", ["vendedor", "equipo", "segmento"], default_period=None)
as_of = data.data_as_of()
pk = {"start": as_of, "end": as_of}  # the balance at the data date; DSO's 90-day window ends there
catalog = data.engine().catalog
p = palette()

# ---------------------------------------------------------------- KPIs at the data date
k = data.query(metrics=["cxc_saldo", "cxc_vencido", "cxc_vencido_pct", "cxc_vencido_90", "dso"], filters=filters, **pk)
row = k.rows.iloc[0]
if pd.notna(row.cxc_saldo):  # a balance with nothing overdue: no rows to sum is $0, not "no data"
    for m in ("cxc_vencido", "cxc_vencido_pct", "cxc_vencido_90"):
        row[m] = 0.0 if pd.isna(row[m]) else row[m]
label = lambda m: tx(catalog.metrics[m].label)  # noqa: E731
cols = st.columns(4)
with cols[0]:
    kpi(label("cxc_saldo"), fmt.money(row.cxc_saldo))
with cols[1]:
    share = f"{fmt.pct(row.cxc_vencido_pct, 0)} {t('of_balance')}" if pd.notna(row.cxc_vencido_pct) else None
    kpi(label("cxc_vencido"), fmt.money(row.cxc_vencido), share, up_is_good=None)
with cols[2]:
    kpi(label("cxc_vencido_90"), fmt.money(row.cxc_vencido_90))
with cols[3]:
    kpi(label("dso"), f"{fmt.number(row.dso)} {t('days')}" if pd.notna(row.dso) else fmt.number(row.dso))
st.caption(t("ar_incl_iva"))

# ---------------------------------------------------------------- aging buckets + overdue by salesperson
aging = data.insight("ar_aging", filters=filters)
by_sp = data.insight("ar_aging", by="vendedor", filters=filters)
buckets = aging.summary["buckets"]
bucket_names = [t("bucket_current"), *AR_BUCKETS[1:]]  # "Al corriente" is UI text; the rest are day ranges
age_table = pd.DataFrame({"antiguedad": bucket_names, "cxc_saldo": list(buckets.values())})
money_cols = {"saldo": ("Saldo", "Balance", "MXN"), "vencido": ("Vencido", "Overdue", "MXN"),
              "Al corriente": ("Al corriente", "Current", "MXN"),
              **{b: (b, b, "MXN") for b in AR_BUCKETS[1:]}}  # fmt: skip

c1, c2 = st.columns(2)
with c1:
    has_ar = aging.summary["balance"] > 0
    chart = charts.columns(bucket_names, list(buckets.values()), colors=p.ar_ramp,
                           text=[fmt.money(v) for v in buckets.values()], height=260) if has_ar else None  # fmt: skip
    alt = t("alt_ar_age").format(overdue=fmt.money(aging.summary["overdue"]), total=fmt.money(aging.summary["balance"]),
                                 over90=fmt.money(aging.summary["over_90"]))  # fmt: skip
    chart_card(t("ar_by_age"), chart, age_table, [aging], key="cob_age", alt=alt, caption=t("ar_age_caption"),
               column_config=table_config(age_table.columns, {
                   "antiguedad": ("Días vencido", "Days past due", None)}))  # fmt: skip
with c2:
    r = by_sp.rows[by_sp.rows["vencido"] > 0]
    chart = alt = None
    if not r.empty:
        chart = charts.hbar(r["vendedor"], r["vencido"], [fmt.money(v) for v in r["vencido"]],
                            hover=[f"{fmt.money(v)} {t('overdue_word')} · {fmt.money(s)} {t('balance_word')} · "
                                   f"90+: {fmt.money(n)}" for v, s, n in zip(r["vencido"], r["saldo"], r["90+"])])  # fmt: skip
        alt = t("alt_overdue_sp").format(name=r.iloc[0]["vendedor"], v=fmt.money(r.iloc[0]["vencido"]))
    chart_card(t("overdue_by_sp"), chart, r, [by_sp], key="cob_overdue_sp", alt=alt or t("no_data"),
               column_config=table_config(r.columns, money_cols))  # fmt: skip

# ---------------------------------------------------------------- late payers (I7) + churned customers (I8)
c1, c2 = st.columns(2)
with c1:
    late = data.insight("late_payers", filters=filters)
    lr = late.rows
    chart = charts.hbar(lr["cliente"], lr["dias_atraso_promedio"],
                        [f"{fmt.number(v)} {t('days')}" for v in lr["dias_atraso_promedio"]],
                        hover=[f"{fmt.money(v)} {t('overdue_word')} · {plazo}" for v, plazo in zip(lr["vencido"], lr["plazo"])]
                        ) if not lr.empty else None  # fmt: skip
    chart_card(t("late_payers"), chart, lr, [late], key="cob_late", alt=tx(late.headline),
               caption=f"{tx(late.headline)} {t('late_payers_caption')}",
               column_config=table_config(lr.columns, {
                   "plazo": ("Plazo de pago", "Payment terms", None),
                   "dias_atraso_promedio": ("Días de atraso (promedio)", "Days late (average)", "days"),
                   "dias_para_pagar": ("Días para pagar", "Days to pay", "days"),
                   "facturas_pagadas": ("Facturas pagadas", "Invoices paid", "count"), **money_cols}))  # fmt: skip
with c2:
    churned = data.insight("churned_customers", filters=filters)
    table_card(t("churned"), churned.rows, [churned], key="cob_churned", alt=tx(churned.headline),
               caption=tx(churned.headline),
               column_config=table_config(churned.rows.columns, {
                   "ultima_factura": ("Última factura", "Last invoice", None),
                   "dias_inactivo": ("Días sin comprar", "Days without buying", "days"),
                   "ingreso_previo": ("Venta 180 días previos", "Sales, prior 180 days", "MXN"),
                   "facturas_previas": ("Facturas previas", "Prior invoices", "count")}))  # fmt: skip
