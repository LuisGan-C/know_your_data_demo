"""Inventario: stock value, its age, and the stock that hasn't moved in 180+ days (I6).

Inventory is a snapshot at the data date, so the page has no period selector: every figure is
read at `data_as_of` (the engine takes the latest snapshot on or before it).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboards.core import charts, data, fmt
from dashboards.core.filters import filter_row
from dashboards.core.i18n import t, tx
from dashboards.core.theme import palette
from dashboards.core.widgets import chart_card, kpi, page_header, table_card, table_config

page_header(t("inventory_title"), t("inventory_sub"))
_, filters = filter_row("inventario", ["almacen", "categoria"], default_period=None, values_metric="valor_inventario")
as_of = data.data_as_of()
pk = {"start": as_of, "end": as_of}  # the snapshot at the data date; dias_inventario's 90-day window ends there
catalog = data.engine().catalog
dead = data.insight("dead_stock", filters=filters)
p = palette()

# ---------------------------------------------------------------- KPIs at the data date
kpi_metrics = ["valor_inventario", "valor_sin_movimiento_180", "dias_inventario", "dias_sin_movimiento"]
k = data.query(metrics=kpi_metrics, filters=filters, **pk)
row = k.rows.iloc[0]
if pd.notna(row.valor_inventario) and pd.isna(row.valor_sin_movimiento_180):
    row.valor_sin_movimiento_180 = 0.0  # stock, but none of it idle: no rows to sum is $0, not "no data"


def in_days(v: float) -> str:
    return f"{fmt.number(v)} {t('days')}" if pd.notna(v) else fmt.number(v)


cols = st.columns(4)
with cols[0]:
    kpi(tx(catalog.metrics["valor_inventario"].label), fmt.money(row.valor_inventario))
with cols[1]:
    kpi(tx(catalog.metrics["valor_sin_movimiento_180"].label), fmt.money(row.valor_sin_movimiento_180),
        f"{fmt.pct(dead.summary['share_of_inventory'], 0)} {t('of_inventory')}", up_is_good=None)  # fmt: skip
with cols[2]:
    kpi(tx(catalog.metrics["dias_inventario"].label), in_days(row.dias_inventario))
with cols[3]:
    kpi(tx(catalog.metrics["dias_sin_movimiento"].label), in_days(row.dias_sin_movimiento))

# ---------------------------------------------------------------- value by age + dead stock by warehouse
aging = dead.summary["aging"]
age_table = pd.DataFrame({"antiguedad": list(aging), "valor_inventario": list(aging.values())})
by_wh = data.query(metrics=["valor_sin_movimiento_180", "valor_inventario"], by=["almacen"], filters=filters, **pk)
by_cat = data.query(metrics=["valor_sin_movimiento_180", "valor_inventario"], by=["categoria"], filters=filters, **pk)


def dead_bars(result, dim: str, alt_key: str) -> tuple[charts.Chart | None, pd.DataFrame, str]:
    """Ranked bars of dead-stock value per `dim` (only groups that have some), hover = of how much stock."""
    r = result.rows[result.rows["valor_sin_movimiento_180"].fillna(0) > 0]
    if r.empty:
        return None, r, t("no_data")
    chart = charts.hbar(r[dim], r["valor_sin_movimiento_180"], [fmt.money(v) for v in r["valor_sin_movimiento_180"]],
                        hover=[f"{fmt.money(d)} {t('of_stock').format(fmt.money(v))}"
                               for d, v in zip(r["valor_sin_movimiento_180"], r["valor_inventario"])])  # fmt: skip
    top = r.iloc[0]
    return chart, r, t(alt_key).format(name=top[dim], v=fmt.money(top.valor_sin_movimiento_180))


c1, c2 = st.columns(2)
with c1:
    has_stock = dead.summary["inventory_value"] > 0
    chart = charts.columns(list(aging), list(aging.values()), colors=p.stock_ramp,
                           text=[fmt.money(v) for v in aging.values()], height=260) if has_stock else None  # fmt: skip
    alt = t("alt_stock_age").format(old=fmt.money(aging["180+"]), total=fmt.money(dead.summary["inventory_value"]))
    chart_card(t("stock_by_age"), chart, age_table, [dead], key="inv_age",
               alt=alt, caption=t("stock_age_caption"),
               column_config=table_config(age_table.columns, {
                   "antiguedad": ("Días sin movimiento", "Days without movement", None)}))  # fmt: skip
with c2:
    chart, r, alt = dead_bars(by_wh, "almacen", "alt_dead_wh")
    chart_card(t("dead_by_warehouse"), chart, r, [by_wh], key="inv_dead_wh", alt=alt,
               column_config=table_config(r.columns))  # fmt: skip

# ---------------------------------------------------------------- dead stock by category + the products
c1, c2 = st.columns([2, 3])
with c1:
    chart, r, alt = dead_bars(by_cat, "categoria", "alt_dead_cat")
    chart_card(t("dead_by_category"), chart, r, [by_cat], key="inv_dead_cat", alt=alt,
               column_config=table_config(r.columns))  # fmt: skip
with c2:
    table_card(t("dead_products"), dead.rows, [dead], key="inv_dead_products", alt=tx(dead.headline),
               caption=tx(dead.headline), height=420,
               column_config=table_config(dead.rows.columns, {
                   "codigo": ("Código", "Code", None), "producto": ("Producto", "Product", None),
                   "existencias": ("Unidades", "Units", "qty"), "valor": ("Valor", "Value", "MXN"),
                   "ultimo_movimiento": ("Último movimiento", "Last movement", None),
                   "dias_sin_movimiento": ("Días sin movimiento", "Days without movement", "days")}))  # fmt: skip
