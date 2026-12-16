"""Demo only: gold must reproduce the synthetic plan's answer key (data/scenario).

The plan is the ground truth the generator loaded into Odoo. These tests prove the
whole chain Odoo -> bronze -> silver -> gold loses nothing. They are skipped when
the scenario files are absent (a client deployment). Everything is compared
"as of" the date in plan_report.txt, so they keep passing as the living company
adds new days.

Plan keys map to Odoo through real fields: product_key = product code,
customer_key = customer reference, salesperson login, warehouse code.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from common.settings import PROJECT_ROOT

SCENARIO = PROJECT_ROOT / "data" / "scenario"
AGING = [(-10_000, 0, "Al corriente"), (1, 30, "1-30"), (31, 60, "31-60"), (61, 90, "61-90"), (91, 10_000, "90+")]
STOCK_AGING = [(0, 30, "0-30"), (31, 90, "31-90"), (91, 180, "91-180"), (181, 100_000, "180+")]

pytestmark = pytest.mark.answer_key


def _bucket(days: int, buckets: list[tuple[int, int, str]]) -> str:
    return next(label for lo, hi, label in buckets if lo <= days <= hi)


@pytest.fixture(scope="module")
def plan() -> dict:
    report = SCENARIO / "plan_report.txt"
    if not report.exists():
        pytest.skip("No scenario files: answer-key tests only apply to the demo.")
    as_of = date.fromisoformat(report.read_text(encoding="utf-8").splitlines()[0].split("as of ")[1].strip())
    read = lambda p: pd.read_csv(SCENARIO / p, keep_default_na=False)  # noqa: E731
    so = read("transactions/sales_orders.csv")
    so = so[so["order_date"] <= as_of.isoformat()]
    sl = read("transactions/sales_lines.csv").merge(
        so[["order_key", "order_date", "salesperson_key", "customer_key"]], on="order_key")
    return {
        "as_of": as_of, "so": so, "sl": sl,
        "products": read("master/products.csv"), "categories": read("master/categories.csv"),
        "customers": read("master/customers.csv"), "salespeople": read("master/salespeople.csv"),
        "warehouses": read("master/warehouses.csv"), "snapshots": read("transactions/stock_snapshots.csv"),
    }


@pytest.fixture(scope="module")
def df(con):
    return lambda sql, params=None: con.execute(sql, params or []).df()


def test_monthly_revenue_and_cost(plan, df) -> None:
    exp = plan["so"].assign(ym=plan["so"]["order_date"].str[:7]).groupby("ym")[["amount_untaxed", "cost_total"]].sum()
    got = df("""SELECT strftime(invoice_date, '%Y-%m') AS ym, sum(revenue) AS revenue, sum(cost) AS cost
                FROM gold.fact_sales_line WHERE invoice_date <= ? GROUP BY 1""", [plan["as_of"]]).set_index("ym")
    joined = exp.join(got, how="outer")
    assert (joined["amount_untaxed"] - joined["revenue"]).abs().max() <= 0.01
    assert (joined["cost_total"] - joined["cost"]).abs().max() <= 0.05


def test_salespeople_revenue_discount_margin(plan, df) -> None:
    sl = plan["sl"].assign(gross=lambda d: d["qty"] * d["price_unit"], margin=lambda d: d["subtotal"] - d["cost"])
    exp = sl.groupby("salesperson_key")[["subtotal", "gross", "margin"]].sum()
    exp.index = exp.index.map(dict(zip(plan["salespeople"]["salesperson_key"], plan["salespeople"]["login"])))
    got = df("""SELECT s.login, sum(f.revenue) AS revenue, sum(f.gross_amount) AS gross_g,
                       sum(f.gross_margin) AS margin_g
                FROM gold.fact_sales_line f JOIN gold.dim_salesperson s USING (salesperson_id)
                WHERE f.invoice_date <= ? GROUP BY 1""", [plan["as_of"]]).set_index("login")
    j = exp.join(got, how="outer")
    # Revenue: compare document totals (round_globally: Odoo's line amounts can differ from the
    # plan's line subtotals by centavos, while each invoice total matches exactly).
    doc = plan["so"].groupby("salesperson_key")["amount_untaxed"].sum()
    doc.index = doc.index.map(dict(zip(plan["salespeople"]["salesperson_key"], plan["salespeople"]["login"])))
    assert (doc - j["revenue"]).abs().max() <= 0.01
    discount_gap = ((1 - j["subtotal"] / j["gross"]) - (1 - j["revenue"] / j["gross_g"])).abs().max()
    assert discount_gap <= 1e-6
    assert ((j["margin"] / j["subtotal"]) - (j["margin_g"] / j["revenue"])).abs().max() <= 1e-4


def test_customer_segments(plan, df) -> None:
    labels = {"key": "Cuenta clave", "regular": "Regular", "occasional": "Ocasional"}
    exp = dict(zip(plan["customers"]["customer_key"], plan["customers"]["segment"].map(labels)))
    got = dict(df("SELECT customer_ref, segment FROM gold.dim_customer WHERE customer_ref IS NOT NULL").values)
    wrong = {k: (v, got.get(k)) for k, v in exp.items() if got.get(k) != v}
    assert not wrong, f"{len(wrong)} customers with the wrong segment, e.g. {list(wrong.items())[:3]}"


def _plan_open_invoices(plan) -> pd.DataFrame:
    a = plan["as_of"].isoformat()
    inv = plan["so"]
    open_inv = inv[(inv["payment_date"] == "") | (inv["payment_date"] > a)].copy()
    days = (pd.Timestamp(a) - pd.to_datetime(open_inv["due_date"])).dt.days
    return open_inv.assign(bucket=[_bucket(d, AGING) for d in days])


def test_receivables_and_aging_as_of(plan, df) -> None:
    exp = _plan_open_invoices(plan).groupby("bucket")["amount_total"].sum()
    got = df("""SELECT CASE WHEN dd <= 0 THEN 'Al corriente' WHEN dd <= 30 THEN '1-30' WHEN dd <= 60 THEN '31-60'
                            WHEN dd <= 90 THEN '61-90' ELSE '90+' END AS bucket, sum(amount_total) AS ar
                FROM (SELECT *, date_diff('day', due_date, CAST(? AS DATE)) AS dd FROM gold.fact_ar_invoice
                      WHERE invoice_date <= ? AND (paid_date IS NULL OR paid_date > ?))
                GROUP BY 1""", [plan["as_of"]] * 3).set_index("bucket")["ar"]
    j = pd.concat([exp, got], axis=1, keys=["plan", "gold"]).fillna(0)
    assert (j["plan"] - j["gold"]).abs().max() <= 0.01, j.to_string()


def test_dso(plan, scalar) -> None:
    a = plan["as_of"]
    so = plan["so"]
    ar = _plan_open_invoices(plan)["amount_total"].sum()
    sales_90 = so[so["invoice_date"] > (a - timedelta(days=90)).isoformat()]["amount_total"].sum()
    gold = scalar("""SELECT sum(amount_total) FILTER (WHERE paid_date IS NULL OR paid_date > $1)
                            / sum(amount_total) FILTER (WHERE invoice_date > $1 - INTERVAL 90 DAY) * 90
                     FROM gold.fact_ar_invoice WHERE invoice_date <= $1""", [a])
    assert abs(gold - ar / sales_90 * 90) <= 0.01


def test_inventory_at_last_month_end(plan, df) -> None:
    snaps = plan["snapshots"]
    snap_date = snaps.loc[snaps["snapshot_date"] <= plan["as_of"].isoformat(), "snapshot_date"].max()
    exp = snaps[snaps["snapshot_date"] == snap_date].copy()
    exp["warehouse_code"] = exp["warehouse_key"].map(dict(zip(plan["warehouses"]["warehouse_key"],
                                                               plan["warehouses"]["code"])))  # fmt: skip
    exp["age"] = (pd.Timestamp(snap_date) - pd.to_datetime(exp["last_move_date"])).dt.days
    exp["bucket"] = [_bucket(d, STOCK_AGING) for d in exp["age"]]
    got = df("""SELECT p.product_code AS product_key, w.warehouse_code, i.qty AS qty_gold, i.value AS value_gold,
                       i.last_move_date AS last_move_gold, i.aging_bucket
                FROM gold.fact_inventory_snapshot i JOIN gold.dim_product p USING (product_id)
                JOIN gold.dim_warehouse w USING (warehouse_id) WHERE i.snapshot_date = ?""", [date.fromisoformat(snap_date)])
    j = exp[exp["qty"] != 0].merge(got, on=["product_key", "warehouse_code"], how="outer")
    assert j["qty_gold"].notna().all() and j["qty"].notna().all(), "product/warehouse pairs differ"
    assert (j["qty"] - j["qty_gold"]).abs().max() <= 1e-6
    assert (j["last_move_date"] == j["last_move_gold"].astype(str)).all()
    by_wh = j.groupby("warehouse_code")[["value", "value_gold"]].sum()
    assert ((by_wh["value_gold"] / by_wh["value"]) - 1).abs().max() <= 1e-4, by_wh.to_string()
    by_bucket = j.groupby("bucket")[["value", "value_gold"]].sum()
    assert ((by_bucket["value_gold"] / by_bucket["value"]) - 1).abs().max() <= 1e-3, by_bucket.to_string()


def test_margin_erosion_category_by_quarter(plan, df) -> None:
    """I2: the eroding category's quarterly margin, computed from gold, equals the plan's."""
    eroding = plan["categories"].loc[plan["categories"]["sim_margin_erosion"].astype(str) == "True"]
    sl = plan["sl"].merge(plan["products"][["product_key", "category_code"]], on="product_key")
    for code, name in zip(eroding["category_code"], eroding["name"]):
        part = sl[sl["category_code"] == code]
        q = part["order_date"].str[:4] + "-T" + ((part["order_date"].str[5:7].astype(int) - 1) // 3 + 1).astype(str)
        exp = part.groupby(q)[["subtotal", "cost"]].sum()
        exp = 1 - exp["cost"] / exp["subtotal"]
        got = df("""SELECT d.year_quarter, 1 - sum(f.cost) / sum(f.revenue) AS gm
                    FROM gold.fact_sales_line f JOIN gold.dim_product p USING (product_id)
                    JOIN gold.dim_date d ON d.date = f.invoice_date
                    WHERE p.category_name = ? AND f.invoice_date <= ? GROUP BY 1""", [name, plan["as_of"]])
        got = got.set_index("year_quarter")["gm"]
        assert (exp - got).abs().max() <= 1e-4, f"{name}: plan {exp.round(4).to_dict()} gold {got.round(4).to_dict()}"


def test_pareto_and_negative_margin_products(plan, df) -> None:
    """I3 and I4 computed from gold equal the plan."""
    sl = plan["sl"].assign(margin=lambda d: d["subtotal"] - d["cost"])
    gp = sl.groupby("product_key")["margin"].sum().sort_values(ascending=False)
    exp_share = gp.head(round(len(gp) * 0.2)).sum() / gp[gp > 0].sum()
    g = df("""SELECT p.product_code, sum(f.gross_margin) AS gm FROM gold.fact_sales_line f
              JOIN gold.dim_product p USING (product_id) WHERE f.invoice_date <= ? GROUP BY 1
              ORDER BY gm DESC""", [plan["as_of"]])
    got_share = g["gm"].head(round(len(g) * 0.2)).sum() / g.loc[g["gm"] > 0, "gm"].sum()
    assert abs(exp_share - got_share) <= 1e-4

    since = (plan["as_of"] - timedelta(days=90)).isoformat()
    recent = sl[sl["order_date"] > since].groupby("product_key")["margin"].sum()
    exp_neg = set(recent[recent < 0].index)
    got_neg = set(df("""SELECT p.product_code FROM gold.fact_sales_line f JOIN gold.dim_product p USING (product_id)
                        WHERE f.invoice_date > CAST(? AS DATE) AND f.invoice_date <= ?
                        GROUP BY 1 HAVING sum(f.gross_margin) < 0""",
                     [since, plan["as_of"]])["product_code"])  # fmt: skip
    assert exp_neg == got_neg
