"""Insight functions I1-I9: the planted business findings, computed from gold only.

These back the specialized MCP tools (Phase 7) and the "Hallazgos" dashboard page.
Each returns an `InsightResult`: a table, the key figures (`summary`), a templated
headline in Spanish and English, the definition, and every SQL statement it ran.

Aggregates go through the metrics engine. Lists of individual products/customers use
SQL grouped by id (names are not guaranteed unique in a client's Odoo), always with
`?` parameters. Nothing here reads the plan's hidden `sim_*` columns: the insights are
discovered from Odoo data.

Usage:
    from metrics import MetricsEngine
    from metrics.insights import Insights
    ins = Insights(MetricsEngine.open("data/publish/kyd_gold.duckdb"))
    ins.dead_stock().headline.es
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import pandas as pd

from metrics.catalog import Text
from metrics.engine import MetricsEngine, Query
from metrics.periods import Period, custom_period

MONTHS_ES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre"]  # fmt: skip
MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December"]  # fmt: skip
AR_BUCKETS = ["Al corriente", "1-30", "31-60", "61-90", "90+"]
STOCK_BUCKETS = ["0-30", "31-90", "91-180", "180+"]
EARLY_MONTH_SHARE = 1 / 3  # pacing projections are flagged as unreliable before a third of the month


@dataclass
class InsightResult:
    insight: str  # "I1".."I9"
    title: Text
    headline: Text
    definition: Text
    data_as_of: date
    period: Period | None
    rows: pd.DataFrame
    summary: dict[str, Any] = field(default_factory=dict)
    queries: list[tuple[str, list[Any]]] = field(default_factory=list)  # (sql, params) in run order


def _m(x: float) -> str:
    """Millions of MXN, e.g. 5.30 M."""
    return f"{x / 1e6:,.2f} M"


def _pct(x: float, digits: int = 1) -> str:
    return f"{x * 100:.{digits}f}%"


class Insights:
    def __init__(self, engine: MetricsEngine) -> None:
        self.engine = engine
        self.as_of: date = engine.data_as_of

    # ------------------------------------------------------------------ helpers
    def _query(self, log: list, **kw: Any) -> pd.DataFrame:
        r = self.engine.run(Query(**kw))
        log.append((r.sql, r.params))
        return r.rows

    def _sql(self, log: list, sql: str, params: list[Any]) -> pd.DataFrame:
        log.append((sql, params))
        return self.engine.con.execute(sql, params).df()

    def _period(self, period: str | Period | None, default: str) -> Period:
        """A period name (resolved against the data date) or an already-resolved Period (e.g. a custom range)."""
        if isinstance(period, Period):
            return period
        return self.engine.resolve(Query(metrics=["ingreso_neto"], period=period or default))

    def _sales_filters(self, filters: dict[str, list[str]] | None) -> tuple[str, list[Any]]:
        """SQL conditions on fact_sales_line (alias f) for dimension filters, e.g. {"equipo": ["Norte"]}."""
        return self._fact_filters("ventas", filters)

    def _fact_filters(self, fact: str, filters: dict[str, list[str]] | None) -> tuple[str, list[Any]]:
        """SQL conditions on a catalog fact's table (alias f) for dimension filters.

        Only dimensions the fact carries a key for are allowed (no time dimensions: use the
        period). Table/column names come from the catalog; filter values are always parameters.
        """
        cat = self.engine.catalog
        keys = cat.facts[fact].keys
        sql, params = "", []
        for name, values in (filters or {}).items():
            dim = cat.dimensions.get(name)
            if dim is None or dim.is_time or dim.key not in keys or not values:
                raise ValueError(f"Can't filter {fact} by {name!r}")
            sql += (f" AND f.{dim.key} IN (SELECT {dim.key} FROM {dim.table} "
                    f"WHERE {dim.column} IN ({', '.join('?' * len(values))}))")  # fmt: skip
            params += list(values)
        return sql, params

    # ------------------------------------------------------------------ I1
    def seasonality_yoy(self) -> InsightResult:
        """I1: average revenue per calendar month (closed months only), low season vs peak, and YoY growth."""
        log: list = []
        closed_end = self.as_of if self.as_of == _month_end(self.as_of) else self.as_of.replace(day=1) - timedelta(days=1)
        monthly = self._query(log, metrics=["ingreso_neto"], by=["mes"], start=self.engine.history_start, end=closed_end)
        monthly["month"] = monthly["mes"].str[5:7].astype(int)
        monthly["year"] = monthly["mes"].str[:4].astype(int)

        by_month = monthly.groupby("month")["ingreso_neto"].mean()
        rows = pd.DataFrame({
            "mes_num": by_month.index,
            "mes": [MONTHS_ES[m - 1] for m in by_month.index],
            "month": [MONTHS_EN[m - 1] for m in by_month.index],
            "ingreso_promedio": by_month.values,
            "indice": by_month.values / by_month.mean(),
        }).sort_values("ingreso_promedio", ascending=False, ignore_index=True)  # fmt: skip

        low = monthly.loc[monthly["month"].isin([12, 1]), "ingreso_neto"].mean()
        peak = monthly.loc[monthly["month"].isin([9, 10, 11]), "ingreso_neto"].mean()
        cur_year = closed_end.year
        last_month = closed_end.month
        ytd = lambda y: monthly.loc[(monthly["year"] == y) & (monthly["month"] <= last_month), "ingreso_neto"].sum()  # noqa: E731
        growth = ytd(cur_year) / ytd(cur_year - 1) - 1 if ytd(cur_year - 1) else float("nan")
        top3 = list(rows["mes"].head(3))
        summary = {"low_vs_peak": low / peak, "yoy_growth": growth, "yoy_through_month": last_month,
                   "strongest_months": top3, "closed_through": closed_end}  # fmt: skip
        headline = Text(
            es=f"Tus meses más fuertes son {', '.join(top3)}. Dic–ene vende {_pct(low / peak, 0)} de sep–nov; "
               f"{cur_year} va {growth * 100:+.1f}% vs {cur_year - 1} (ene–{MONTHS_ES[last_month - 1][:3]}).",
            en=f"Your strongest months are {', '.join(MONTHS_EN[m - 1] for m in rows['mes_num'].head(3))}. "
               f"Dec–Jan sells {_pct(low / peak, 0)} of Sep–Nov; {cur_year} is {growth * 100:+.1f}% vs "
               f"{cur_year - 1} (Jan–{MONTHS_EN[last_month - 1][:3]}).",
        )  # fmt: skip
        return InsightResult("I1", Text(es="Estacionalidad y crecimiento", en="Seasonality and growth"), headline,
                             Text(es="Promedio de ingreso neto por mes calendario, solo meses cerrados. Crecimiento: "
                                     "mismos meses cerrados del año actual contra el anterior.",
                                  en="Average net revenue per calendar month, closed months only. Growth: the same "
                                     "closed months of this year vs last year."),
                             self.as_of, custom_period(self.engine.history_start, closed_end), rows, summary, log)  # fmt: skip

    # ------------------------------------------------------------------ I2
    def margin_trend(self, grain: str = "trimestre", by: str | None = "categoria", period: str | None = "todo",
                     filters: dict[str, list[str]] | None = None) -> InsightResult:
        """I2: margin % per period (and group); the group whose margin dropped the most, first vs last period."""
        log: list = []
        p = self._period(period, "todo")
        dims = [grain] + ([by] if by else [])
        series = self._query(log, metrics=["margen_pct", "ingreso_neto"], by=dims, start=p.start, end=p.end,
                             filters=filters or {})  # fmt: skip
        key = by or "_total"
        if not by:
            series[key] = "Total"
        rows = []
        for group, g in series[series["ingreso_neto"] > 0].sort_values(grain).groupby(key):
            if len(g) < 2:
                continue
            first, last = g.iloc[0], g.iloc[-1]
            rows.append({key: group, "periodo_inicial": first[grain], "margen_inicial": first["margen_pct"],
                         "periodo_final": last[grain], "margen_final": last["margen_pct"],
                         "cambio_pp": (last["margen_pct"] - first["margen_pct"]) * 100})  # fmt: skip
        table = pd.DataFrame(rows).sort_values("cambio_pp", ignore_index=True)
        worst = table.iloc[0]
        summary = {"worst": worst[key], "from_period": worst["periodo_inicial"], "from_margin": worst["margen_inicial"],
                   "to_period": worst["periodo_final"], "to_margin": worst["margen_final"],
                   "change_pp": worst["cambio_pp"], "series": series}  # fmt: skip
        headline = Text(
            es=f"{worst[key]} es la que más margen perdió: {_pct(worst['margen_inicial'])} ({worst['periodo_inicial']}) "
               f"→ {_pct(worst['margen_final'])} ({worst['periodo_final']}), {worst['cambio_pp']:+.1f} pp.",
            en=f"{worst[key]} lost the most margin: {_pct(worst['margen_inicial'])} ({worst['periodo_inicial']}) "
               f"→ {_pct(worst['margen_final'])} ({worst['periodo_final']}), {worst['cambio_pp']:+.1f} pp.",
        )  # fmt: skip
        return InsightResult("I2", Text(es="Tendencia de margen", en="Margin trend"), headline,
                             Text(es="Margen bruto (utilidad ÷ ingreso) por periodo; cambio en puntos entre el primer y "
                                     "el último periodo con venta.",
                                  en="Gross margin (profit ÷ revenue) per period; change in points between the first "
                                     "and last period with sales."),
                             self.as_of, p, table, summary, log)  # fmt: skip

    # ------------------------------------------------------------------ I3
    def pareto_products(self, period: str | Period | None = "todo", top_share: float = 0.2,
                        filters: dict[str, list[str]] | None = None) -> InsightResult:
        """I3: share of gross profit made by the top 20% of products, and how many SKUs make 80% of it."""
        log: list = []
        p = self._period(period, "todo")
        fsql, fparams = self._sales_filters(filters)
        rows = self._sql(log, f"""
            SELECT p.product_code AS codigo, p.product_name AS producto, p.category_name AS categoria,
                   sum(f.revenue) AS ingreso_neto, sum(f.gross_margin) AS utilidad_bruta
            FROM gold.fact_sales_line f JOIN gold.dim_product p USING (product_id)
            WHERE f.invoice_date BETWEEN ? AND ?{fsql}
            GROUP BY f.product_id, p.product_code, p.product_name, p.category_name
            ORDER BY utilidad_bruta DESC, codigo""", [p.start, p.end, *fparams])  # fmt: skip
        positive = rows.loc[rows["utilidad_bruta"] > 0, "utilidad_bruta"].sum()
        n_top = round(len(rows) * top_share)
        rows["rank"] = range(1, len(rows) + 1)
        rows["participacion"] = rows["utilidad_bruta"] / positive
        rows["participacion_acumulada"] = rows["participacion"].cumsum()
        rows["es_top"] = rows["rank"] <= n_top
        # No positive profit (e.g. a filter whose sales were all credited): there is no share to report.
        share = rows.loc[rows["es_top"], "utilidad_bruta"].sum() / positive if positive > 0 else float("nan")
        n_80 = int((rows["participacion_acumulada"] < 0.8).sum()) + 1
        summary = {"top_share": share, "n_top": n_top, "n_products": len(rows), "skus_for_80pct": n_80}
        headline = Text(
            es=f"El {_pct(top_share, 0)} de tus productos ({n_top} de {len(rows)}) genera el {_pct(share)} de la "
               f"utilidad bruta; {n_80} productos hacen el 80%.",
            en=f"The top {_pct(top_share, 0)} of your products ({n_top} of {len(rows)}) make {_pct(share)} of gross "
               f"profit; {n_80} products make 80%.",
        )  # fmt: skip
        return InsightResult("I3", Text(es="Productos 80/20", en="80/20 products"), headline,
                             Text(es="Utilidad bruta del 20% de productos con más utilidad ÷ utilidad bruta positiva "
                                     "total.",
                                  en="Gross profit of the top 20% of products by profit ÷ total positive gross profit."),
                             self.as_of, p, rows, summary, log)  # fmt: skip

    # ------------------------------------------------------------------ I4
    def negative_margin_products(self, period: str | Period | None = "ultimos_3m", top: int | None = None,
                                 filters: dict[str, list[str]] | None = None) -> InsightResult:
        """I4: products whose margin over the period is below zero (sold at a loss)."""
        log: list = []
        p = self._period(period, "ultimos_3m")
        fsql, fparams = self._sales_filters(filters)
        rows = self._sql(log, f"""
            SELECT p.product_code AS codigo, p.product_name AS producto, p.category_name AS categoria,
                   sum(f.qty) AS cantidad, sum(f.revenue) AS ingreso_neto, sum(f.cost) AS costo_venta,
                   sum(f.gross_margin) AS utilidad_bruta,
                   sum(f.gross_margin) / nullif(sum(f.revenue), 0) AS margen_pct,
                   count(*) FILTER (WHERE f.gross_margin < 0) AS lineas_con_perdida
            FROM gold.fact_sales_line f JOIN gold.dim_product p USING (product_id)
            WHERE f.invoice_date BETWEEN ? AND ?{fsql}
            GROUP BY f.product_id, p.product_code, p.product_name, p.category_name
            HAVING sum(f.gross_margin) < 0
            ORDER BY utilidad_bruta, codigo""", [p.start, p.end, *fparams])  # fmt: skip
        lines = self._sql(log, f"SELECT count(*) AS n FROM gold.fact_sales_line f WHERE f.invoice_date BETWEEN ? AND ? "
                               f"AND f.gross_margin < 0{fsql}", [p.start, p.end, *fparams])["n"].iloc[0]  # fmt: skip
        loss = rows["utilidad_bruta"].sum()
        summary = {"n_products": len(rows), "loss": loss, "negative_lines": int(lines)}
        if top:
            rows = rows.head(top)
        headline = Text(
            es=f"{p.label_es}: {summary['n_products']} productos se vendieron con pérdida, "
               f"{loss:,.0f} MXN en {lines:,} renglones.",
            en=f"{p.label_en}: {summary['n_products']} products were sold at a loss, "
               f"{loss:,.0f} MXN over {lines:,} lines.",
        )  # fmt: skip
        return InsightResult("I4", Text(es="Productos con margen negativo", en="Negative-margin products"), headline,
                             Text(es="Productos cuya utilidad bruta sumada en el periodo es menor que cero.",
                                  en="Products whose summed gross profit over the period is below zero."),
                             self.as_of, p, rows, summary, log)  # fmt: skip

    # ------------------------------------------------------------------ I5
    def discount_by_salesperson(self, period: str | None = "ytd") -> InsightResult:
        """I5: revenue rank, discount % and margin % per salesperson, and the margin gap vs everyone else."""
        log: list = []
        p = self._period(period, "ytd")
        rows = self._query(log, metrics=["ingreso_neto", "utilidad_bruta", "descuento_pct", "margen_pct"],
                           by=["vendedor"], start=p.start, end=p.end)  # fmt: skip
        rows = rows[rows["ingreso_neto"].fillna(0) != 0].reset_index(drop=True)
        rows["rank_ingreso"] = rows["ingreso_neto"].rank(ascending=False, method="min").astype(int)
        rev, gp = rows["ingreso_neto"].sum(), rows["utilidad_bruta"].sum()
        rows["margen_resto"] = (gp - rows["utilidad_bruta"]) / (rev - rows["ingreso_neto"])
        rows["brecha_margen_pp"] = (rows["margen_pct"] - rows["margen_resto"]) * 100
        rows = rows.sort_values("descuento_pct", ascending=False, ignore_index=True)
        top = rows.iloc[0]
        summary = {"top_discounter": top["vendedor"], "discount": top["descuento_pct"], "revenue_rank": top["rank_ingreso"],
                   "margin": top["margen_pct"], "margin_gap_pp": top["brecha_margen_pp"]}  # fmt: skip
        headline = Text(
            es=f"{top['vendedor']} da el mayor descuento ({_pct(top['descuento_pct'])}), es #{top['rank_ingreso']} en "
               f"venta y su margen está {abs(top['brecha_margen_pp']):.1f} pp "
               f"{'debajo' if top['brecha_margen_pp'] < 0 else 'arriba'} del resto.",
            en=f"{top['vendedor']} gives the largest discount ({_pct(top['descuento_pct'])}), ranks #{top['rank_ingreso']} "
               f"in revenue, and their margin is {abs(top['brecha_margen_pp']):.1f} pp "
               f"{'below' if top['brecha_margen_pp'] < 0 else 'above'} the rest.",
        )  # fmt: skip
        return InsightResult("I5", Text(es="Descuento por vendedor", en="Discount by salesperson"), headline,
                             Text(es="Descuento = 1 − ingreso neto ÷ venta a precio de lista. Brecha = margen del "
                                     "vendedor − margen del resto del equipo.",
                                  en="Discount = 1 − net revenue ÷ sales at list price. Gap = the salesperson's margin "
                                     "− everyone else's margin."),
                             self.as_of, p, rows, summary, log)  # fmt: skip

    # ------------------------------------------------------------------ I6
    def dead_stock(self, min_days: int = 180, as_of: date | None = None, top: int | None = None,
                   filters: dict[str, list[str]] | None = None) -> InsightResult:  # fmt: skip
        """I6: stock with no movement for more than `min_days`, at the latest snapshot on or before `as_of`.

        `filters` (e.g. {"almacen": ["CEDIS"], "categoria": [...]}) narrow every figure, including
        the inventory total that `share_of_inventory` divides by.
        """
        log: list = []
        fsql, fparams = self._fact_filters("inventario", filters)
        snap = self._sql(log, "SELECT max(snapshot_date) AS d FROM gold.fact_inventory_snapshot WHERE snapshot_date <= ?",
                         [as_of or self.as_of])["d"].iloc[0].date()  # fmt: skip
        aging = self._sql(log, f"""
            SELECT f.aging_bucket, sum(f.value) AS valor FROM gold.fact_inventory_snapshot f
            WHERE f.snapshot_date = ?{fsql} GROUP BY 1""", [snap, *fparams]).set_index("aging_bucket")["valor"]  # fmt: skip
        rows = self._sql(log, f"""
            SELECT p.product_code AS codigo, p.product_name AS producto, p.category_name AS categoria,
                   w.warehouse_name AS almacen, f.qty AS existencias, f.value AS valor,
                   f.last_move_date AS ultimo_movimiento, f.days_since_last_move AS dias_sin_movimiento
            FROM gold.fact_inventory_snapshot f
            JOIN gold.dim_product p USING (product_id) JOIN gold.dim_warehouse w USING (warehouse_id)
            WHERE f.snapshot_date = ? AND f.days_since_last_move > ?{fsql}
            ORDER BY valor DESC, codigo, almacen""", [snap, min_days, *fparams])  # fmt: skip
        total = float(aging.sum())
        value = float(rows["valor"].sum())
        summary = {"snapshot_date": snap, "value": value, "share_of_inventory": value / total if total else 0.0,
                   "lines": len(rows), "products": rows["codigo"].nunique(), "inventory_value": total,
                   "aging": {b: float(aging.get(b, 0.0)) for b in STOCK_BUCKETS}}  # fmt: skip
        if top:
            rows = rows.head(top)
        headline = Text(
            es=f"Tienes {_m(value)} MXN ({_pct(summary['share_of_inventory'], 0)} del inventario) sin movimiento en más "
               f"de {min_days} días, en {summary['products']} productos (al {snap:%d/%m/%Y}).",
            en=f"You have {_m(value)} MXN ({_pct(summary['share_of_inventory'], 0)} of inventory) with no movement for "
               f"more than {min_days} days, across {summary['products']} products (as of {snap:%Y-%m-%d}).",
        )  # fmt: skip
        return InsightResult("I6", Text(es="Inventario sin movimiento", en="Dead stock"), headline,
                             Text(es="Valor de existencias (cantidad × costo promedio) cuyo último movimiento en su "
                                     "almacén fue hace más de N días.",
                                  en="Value of stock (qty × average cost) whose last movement in its warehouse was more "
                                     "than N days ago."),
                             self.as_of, custom_period(snap, snap), rows, summary, log)  # fmt: skip

    # ------------------------------------------------------------------ I7
    _BUCKET_SQL = """CASE WHEN date_diff('day', f.due_date, a.d) <= 0 THEN 'Al corriente'
                          WHEN date_diff('day', f.due_date, a.d) <= 30 THEN '1-30'
                          WHEN date_diff('day', f.due_date, a.d) <= 60 THEN '31-60'
                          WHEN date_diff('day', f.due_date, a.d) <= 90 THEN '61-90' ELSE '90+' END"""

    def ar_aging(self, by: str | None = None, as_of: date | None = None, top: int | None = None,
                 filters: dict[str, list[str]] | None = None) -> InsightResult:  # fmt: skip
        """I7: open receivables by days past due (Al corriente / 1-30 / 31-60 / 61-90 / 90+), plus DSO.

        `filters` on the receivables fact (vendedor, equipo, segmento, cliente) narrow every figure, DSO included.
        """
        log: list = []
        a = as_of or self.as_of
        groups = {None: "'Total'", "cliente": "c.customer_name", "vendedor": "s.salesperson_name",
                  "segmento": "c.segment"}  # fmt: skip
        if by not in groups:
            raise ValueError(f"by must be one of {[k for k in groups if k]} or None")
        fsql, fparams = self._fact_filters("cxc", filters)
        long = self._sql(log, f"""
            WITH a AS (SELECT CAST(? AS DATE) AS d)
            SELECT {groups[by]} AS grupo, {self._BUCKET_SQL} AS bucket, sum(f.amount_total) AS saldo
            FROM gold.fact_ar_invoice f CROSS JOIN a
            LEFT JOIN gold.dim_customer c ON c.customer_id = f.customer_id
            LEFT JOIN gold.dim_salesperson s ON s.salesperson_id = f.salesperson_id
            WHERE f.invoice_date <= a.d AND (f.paid_date IS NULL OR f.paid_date > a.d){fsql}
            GROUP BY ALL""", [a, *fparams])  # fmt: skip
        table = pd.DataFrame({"grupo": long["grupo"].unique()}).set_index("grupo")
        for b in AR_BUCKETS:  # one column per bucket, in order; 0 where a group has nothing in it
            table[b] = long[long["bucket"] == b].groupby("grupo")["saldo"].sum()
        table = table.fillna(0.0)
        table.insert(0, "saldo", table[AR_BUCKETS].sum(axis=1))
        table["vencido"] = table["saldo"] - table["Al corriente"]
        table = (table.reset_index().sort_values(["vencido", "grupo"], ascending=[False, True], ignore_index=True)
                 .rename(columns={"grupo": by or "total"}))  # fmt: skip
        dso = self._query(log, metrics=["dso"], start=a, end=a, filters=filters or {})["dso"].iloc[0]
        dso = float(dso) if pd.notna(dso) else float("nan")
        total = table[AR_BUCKETS].sum()
        summary = {"as_of": a, "balance": float(total.sum()), "overdue": float(total.sum() - total["Al corriente"]),
                   "over_90": float(total["90+"]), "dso": dso, "buckets": {b: float(total[b]) for b in AR_BUCKETS}}  # fmt: skip
        if top:
            table = table.head(top)
        dso_es = f"DSO {dso:.0f} días" if pd.notna(dso) else "sin facturación en 90 días para el DSO"
        dso_en = f"DSO {dso:.0f} days" if pd.notna(dso) else "no invoicing in 90 days for DSO"
        headline = Text(
            es=f"Por cobrar: {_m(summary['balance'])} MXN con IVA, {_m(summary['overdue'])} vencido y "
               f"{_m(summary['over_90'])} a más de 90 días; {dso_es}.",
            en=f"Receivables: {_m(summary['balance'])} MXN incl. IVA, {_m(summary['overdue'])} overdue and "
               f"{_m(summary['over_90'])} over 90 days; {dso_en}.",
        )  # fmt: skip
        return InsightResult("I7", Text(es="Antigüedad de cartera", en="Receivables aging"), headline,
                             Text(es="Facturas con IVA pendientes de pago a la fecha, por días de vencidas. DSO = saldo "
                                     "÷ facturación con IVA de 90 días × 90.",
                                  en="Unpaid invoices incl. IVA at the date, by days past due. DSO = balance ÷ invoicing "
                                     "incl. IVA over 90 days × 90."),
                             self.as_of, custom_period(a, a), table, summary, log)  # fmt: skip

    def late_payers(self, top: int = 10, days: int = 365, min_invoices: int = 3,
                    filters: dict[str, list[str]] | None = None) -> InsightResult:  # fmt: skip
        """I7: customers who pay latest: amount-weighted days paid after the due date, plus what they owe now.

        `filters` on the receivables fact (vendedor, equipo, segmento, cliente) apply to the invoices on both
        sides: the paid invoices that make the average and the open ones that make the balance.
        """
        log: list = []
        start = self.as_of - timedelta(days=days - 1)
        fsql, fparams = self._fact_filters("cxc", filters)
        rows = self._sql(log, f"""
            WITH paid AS (
                SELECT f.customer_id,
                       sum(f.days_paid_after_due * f.amount_total) / sum(f.amount_total) AS dias_atraso_promedio,
                       avg(f.days_to_pay) AS dias_para_pagar, count(*) AS facturas_pagadas
                FROM gold.fact_ar_invoice f
                WHERE f.move_type = 'out_invoice' AND f.paid_date BETWEEN ? AND ?{fsql}
                GROUP BY 1 HAVING count(*) >= ?
            ),
            open_now AS (
                SELECT f.customer_id, sum(f.amount_total) AS saldo,
                       sum(f.amount_total) FILTER (WHERE f.due_date < ?) AS vencido
                FROM gold.fact_ar_invoice f
                WHERE f.invoice_date <= ? AND (f.paid_date IS NULL OR f.paid_date > ?){fsql}
                GROUP BY 1
            )
            SELECT c.customer_name AS cliente, c.segment AS segmento, c.payment_term_name AS plazo,
                   p.dias_atraso_promedio, p.dias_para_pagar, p.facturas_pagadas,
                   coalesce(o.saldo, 0) AS saldo, coalesce(o.vencido, 0) AS vencido
            FROM paid p JOIN gold.dim_customer c USING (customer_id)
            LEFT JOIN open_now o USING (customer_id)
            ORDER BY p.dias_atraso_promedio DESC, cliente
            LIMIT ?""", [start, self.as_of, *fparams, min_invoices, self.as_of, self.as_of, self.as_of, *fparams, top])  # fmt: skip
        summary = {"worst": None, "worst_days_late": float("nan"), "overdue_top": float(rows["vencido"].sum())}
        if rows.empty:
            headline = Text(es=f"Ningún cliente tiene {min_invoices} o más facturas pagadas en los últimos {days} días.",
                            en=f"No customer has {min_invoices} or more invoices paid in the last {days} days.")  # fmt: skip
        else:
            worst = rows.iloc[0]
            summary |= {"worst": worst["cliente"], "worst_days_late": worst["dias_atraso_promedio"]}
            headline = Text(
                es=f"{worst['cliente']} paga en promedio {worst['dias_atraso_promedio']:.0f} días después del "
                   f"vencimiento; los {len(rows)} más tardados deben {_m(summary['overdue_top'])} MXN vencidos.",
                en=f"{worst['cliente']} pays {worst['dias_atraso_promedio']:.0f} days after the due date on average; "
                   f"the {len(rows)} latest payers owe {_m(summary['overdue_top'])} MXN overdue.",
            )  # fmt: skip
        return InsightResult("I7", Text(es="Clientes que pagan tarde", en="Late payers"), headline,
                             Text(es=f"Días pagados después del vencimiento, promedio ponderado por monto, de facturas "
                                     f"pagadas en los últimos {days} días (mínimo {min_invoices}).",
                                  en=f"Days paid after the due date, amount-weighted, over invoices paid in the last "
                                     f"{days} days (at least {min_invoices})."),
                             self.as_of, custom_period(start, self.as_of), rows, summary, log)  # fmt: skip

    # ------------------------------------------------------------------ I8
    def churned_customers(self, inactive_days: int = 90, min_prior_revenue: float = 100_000,
                          prior_days: int = 180, filters: dict[str, list[str]] | None = None) -> InsightResult:  # fmt: skip
        """I8: customers with no invoice in `inactive_days` who bought at least `min_prior_revenue` before stopping.

        `filters` on the sales fact narrow the invoices read, e.g. {"equipo": ["Norte"]}: customers who stopped
        buying from that team.
        """
        log: list = []
        fsql, fparams = self._sales_filters(filters)
        rows = self._sql(log, f"""
            WITH last AS (
                SELECT f.customer_id, max(f.invoice_date) AS ultima_factura FROM gold.fact_sales_line f
                WHERE TRUE{fsql} GROUP BY 1
            ),
            prior AS (
                SELECT l.customer_id, l.ultima_factura, sum(f.revenue) AS ingreso_previo,
                       count(DISTINCT f.invoice_id) AS facturas_previas
                FROM last l JOIN gold.fact_sales_line f
                  ON f.customer_id = l.customer_id AND f.invoice_date > l.ultima_factura - CAST(? AS INTEGER)
                WHERE TRUE{fsql}
                GROUP BY 1, 2
            )
            SELECT c.customer_name AS cliente, c.segment AS segmento, s.salesperson_name AS vendedor,
                   p.ultima_factura, date_diff('day', p.ultima_factura, CAST(? AS DATE)) AS dias_inactivo,
                   p.ingreso_previo, p.facturas_previas
            FROM prior p JOIN gold.dim_customer c USING (customer_id)
            LEFT JOIN gold.dim_salesperson s ON s.salesperson_id = c.salesperson_id
            WHERE date_diff('day', p.ultima_factura, CAST(? AS DATE)) >= ? AND p.ingreso_previo >= ?
            ORDER BY p.ingreso_previo DESC, cliente""",
            [*fparams, prior_days, *fparams, self.as_of, self.as_of, inactive_days, min_prior_revenue])  # fmt: skip
        summary = {"n_customers": len(rows), "prior_revenue": float(rows["ingreso_previo"].sum())}
        if rows.empty:
            headline = Text(es=f"Ningún cliente relevante dejó de comprar en los últimos {inactive_days} días.",
                            en=f"No significant customer stopped buying in the last {inactive_days} days.")
        else:
            c = rows.iloc[0]
            headline = Text(
                es=f"{len(rows)} cliente(s) dejaron de comprar. El mayor: {c['cliente']} ({c['segmento']}), sin compras "
                   f"desde {c['ultima_factura']:%d/%m/%Y}; compró {_m(c['ingreso_previo'])} MXN en los {prior_days} "
                   f"días previos.",
                en=f"{len(rows)} customer(s) stopped buying. The largest: {c['cliente']} ({c['segmento']}), no purchases "
                   f"since {c['ultima_factura']:%Y-%m-%d}; bought {_m(c['ingreso_previo'])} MXN in the prior "
                   f"{prior_days} days.",
            )  # fmt: skip
        return InsightResult("I8", Text(es="Clientes que dejaron de comprar", en="Churned customers"), headline,
                             Text(es=f"Sin factura en {inactive_days} días o más, y con al menos "
                                     f"{min_prior_revenue:,.0f} MXN facturados en los {prior_days} días anteriores a su "
                                     f"última compra.",
                                  en=f"No invoice for {inactive_days}+ days, and at least {min_prior_revenue:,.0f} MXN "
                                     f"invoiced in the {prior_days} days before their last purchase."),
                             self.as_of, None, rows, summary, log)  # fmt: skip

    # ------------------------------------------------------------------ I9
    def sales_pacing(self, by: str = "vendedor", month: str | None = None) -> InsightResult:
        """I9: month-to-date revenue vs target, and the projected close at the current pace (working days Mon-Sat)."""
        if by not in ("vendedor", "equipo"):
            raise ValueError("by must be 'vendedor' or 'equipo'")
        log: list = []
        start = date.fromisoformat(f"{month}-01") if month else self.as_of.replace(day=1)
        month_end = _month_end(start)
        if start > self.as_of:
            raise ValueError(f"No data for {start:%Y-%m} yet (data as of {self.as_of})")
        cutoff = min(month_end, self.as_of)
        days = self._sql(log, """
            SELECT count(*) FILTER (WHERE date <= ?) AS elapsed, count(*) AS total
            FROM gold.dim_date WHERE date BETWEEN ? AND ? AND day_of_week <= 6""", [cutoff, start, month_end]).iloc[0]  # fmt: skip
        elapsed, total = int(days["elapsed"]), int(days["total"])
        rows = self._query(log, metrics=["ingreso_neto", "meta_ventas", "avance_meta_pct"], by=[by], start=start,
                           end=cutoff)  # fmt: skip
        rows = rows[rows["meta_ventas"].fillna(0) > 0].reset_index(drop=True)
        rows["ingreso_neto"] = rows["ingreso_neto"].fillna(0.0)
        share = elapsed / total if total else 1.0
        rows["esperado_a_la_fecha"] = rows["meta_ventas"] * share
        rows["ritmo_pct"] = rows["ingreso_neto"] / rows["esperado_a_la_fecha"]
        rows["proyeccion_cierre"] = rows["ingreso_neto"] / share if share else float("nan")
        rows["proyeccion_pct"] = rows["proyeccion_cierre"] / rows["meta_ventas"]
        rows = rows.sort_values("proyeccion_pct", ignore_index=True)
        closed = cutoff == month_end
        early = not closed and share < EARLY_MONTH_SHARE
        tot_rev, tot_target = rows["ingreso_neto"].sum(), rows["meta_ventas"].sum()
        summary = {"month": f"{start:%Y-%m}", "closed": closed, "early": early, "working_days_elapsed": elapsed,
                   "working_days_total": total, "attainment": tot_rev / tot_target if tot_target else float("nan"),
                   "projected_pct": (tot_rev / share) / tot_target if tot_target and share else float("nan"),
                   "behind": list(rows.loc[rows["proyeccion_pct"] < 1, by])}  # fmt: skip
        mes = f"{MONTHS_ES[start.month - 1]} {start.year}"
        if closed:
            headline = Text(
                es=f"{mes.capitalize()} cerró en {_pct(summary['attainment'], 0)} de la meta; "
                   f"{len(summary['behind'])} de {len(rows)} no la alcanzaron.",
                en=f"{MONTHS_EN[start.month - 1]} {start.year} closed at {_pct(summary['attainment'], 0)} of target; "
                   f"{len(summary['behind'])} of {len(rows)} missed it.",
            )  # fmt: skip
        else:
            caution_es = " (inicio de mes: proyección poco confiable)" if early else ""
            caution_en = " (early in the month: projection unreliable)" if early else ""
            headline = Text(
                es=f"{mes.capitalize()}: llevas {_pct(summary['attainment'], 0)} de la meta con {elapsed} de {total} días "
                   f"hábiles; al ritmo actual cerrarías en {_pct(summary['projected_pct'], 0)}{caution_es}.",
                en=f"{MONTHS_EN[start.month - 1]} {start.year}: {_pct(summary['attainment'], 0)} of target with {elapsed} "
                   f"of {total} working days; at this pace you'd close at {_pct(summary['projected_pct'], 0)}{caution_en}.",
            )  # fmt: skip
        return InsightResult("I9", Text(es="Avance de ventas vs meta", en="Sales pacing vs target"), headline,
                             Text(es="Ingreso neto del mes a la fecha contra la meta. Proyección = venta a la fecha ÷ días "
                                     "hábiles transcurridos × días hábiles del mes (lunes a sábado, sin feriados).",
                                  en="Month-to-date net revenue vs target. Projection = sales to date ÷ working days "
                                     "elapsed × working days in the month (Mon–Sat, no holidays)."),
                             self.as_of, custom_period(start, cutoff), rows, summary, log)  # fmt: skip


def _month_end(d: date) -> date:
    nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return nxt - timedelta(days=1)
