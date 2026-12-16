"""Demo only: the semantic layer reproduces the synthetic plan's answer key.

Same ground truth as tests/dq/test_answer_key.py, but every number here comes through
the metrics engine (the path dashboards and the agent use), not hand-written SQL.
Everything is compared "as of" the date in plan_report.txt. Skipped without
data/scenario/ (client deployments) or without a built warehouse.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from common.settings import PROJECT_ROOT
from metrics import MetricsEngine, Query
from metrics.insights import Insights

SCENARIO = PROJECT_ROOT / "data" / "scenario"
TARGETS = PROJECT_ROOT / "data" / "targets" / "targets_monthly.csv"

pytestmark = pytest.mark.answer_key


@pytest.fixture(scope="module")
def plan() -> dict:
    report = SCENARIO / "plan_report.txt"
    if not report.exists():
        pytest.skip("No scenario files: answer-key tests only apply to the demo.")
    as_of = date.fromisoformat(report.read_text(encoding="utf-8").splitlines()[0].split("as of ")[1].strip())
    read = lambda p: pd.read_csv(p, keep_default_na=False)  # noqa: E731
    so = read(SCENARIO / "transactions/sales_orders.csv")
    so = so[so["order_date"] <= as_of.isoformat()]
    sl = read(SCENARIO / "transactions/sales_lines.csv").merge(so[["order_key", "order_date", "salesperson_key"]],
                                                               on="order_key")  # fmt: skip
    return {
        "as_of": as_of, "so": so, "sl": sl,
        "products": read(SCENARIO / "master/products.csv"), "categories": read(SCENARIO / "master/categories.csv"),
        "salespeople": read(SCENARIO / "master/salespeople.csv"), "warehouses": read(SCENARIO / "master/warehouses.csv"),
        "snapshots": read(SCENARIO / "transactions/stock_snapshots.csv"), "targets": read(TARGETS),
    }  # fmt: skip


@pytest.fixture(scope="module")
def engine(warehouse_con) -> MetricsEngine:
    return MetricsEngine(warehouse_con)


def ask(engine: MetricsEngine, plan: dict, **kw) -> pd.DataFrame:
    """Run a query over the plan's whole history unless a range is given."""
    kw.setdefault("start", engine.history_start)
    kw.setdefault("end", plan["as_of"])
    return engine.run(Query(**kw)).rows


def _name_to_key(plan: dict) -> dict[str, str]:
    return dict(zip(plan["salespeople"]["name"], plan["salespeople"]["salesperson_key"]))


def test_monthly_revenue_and_cost(engine, plan) -> None:
    so = plan["so"]
    exp = so.assign(mes=so["order_date"].str[:7]).groupby("mes")[["amount_untaxed", "cost_total"]].sum()
    got = ask(engine, plan, metrics=["ingreso_neto", "costo_venta"], by=["mes"]).set_index("mes")
    j = exp.join(got, how="outer")
    assert (j["amount_untaxed"] - j["ingreso_neto"]).abs().max() <= 0.01
    assert (j["cost_total"] - j["costo_venta"]).abs().max() <= 0.05


def test_salespeople_revenue_discount_margin(engine, plan) -> None:
    """I5 inputs: revenue rank, discount % (1 - sum net / sum gross) and margin % per salesperson."""
    sl = plan["sl"].assign(gross=lambda d: d["qty"] * d["price_unit"], margin=lambda d: d["subtotal"] - d["cost"])
    exp = sl.groupby("salesperson_key")[["subtotal", "gross", "margin"]].sum()
    doc = plan["so"].groupby("salesperson_key")["amount_untaxed"].sum()
    got = ask(engine, plan, metrics=["ingreso_neto", "descuento_pct", "margen_pct"], by=["vendedor"])
    got.index = got.pop("vendedor").map(_name_to_key(plan))
    assert (doc - got["ingreso_neto"]).abs().max() <= 0.01
    assert ((1 - exp["subtotal"] / exp["gross"]) - got["descuento_pct"]).abs().max() <= 1e-6
    assert ((exp["margin"] / exp["subtotal"]) - got["margen_pct"]).abs().max() <= 1e-4
    assert got.index[0] == "jcantu"  # the heavy discounter is #1 in revenue
    assert round(got.loc["jcantu", "descuento_pct"], 3) == 0.138


def test_receivables_and_dso(engine, plan) -> None:
    """I7: AR, overdue, 90+ and DSO as of the plan date."""
    a = plan["as_of"]
    so = plan["so"]
    open_inv = so[(so["payment_date"] == "") | (so["payment_date"] > a.isoformat())]
    past_due = (pd.Timestamp(a) - pd.to_datetime(open_inv["due_date"])).dt.days
    invoiced_90 = so[so["invoice_date"] > (a - timedelta(days=90)).isoformat()]["amount_total"].sum()
    row = ask(engine, plan, metrics=["cxc_saldo", "cxc_vencido", "cxc_vencido_90", "dso"]).iloc[0]
    assert row.cxc_saldo == pytest.approx(open_inv["amount_total"].sum(), abs=0.01)
    assert row.cxc_vencido == pytest.approx(open_inv.loc[past_due > 0, "amount_total"].sum(), abs=0.01)
    assert row.cxc_vencido_90 == pytest.approx(open_inv.loc[past_due > 90, "amount_total"].sum(), abs=0.01)
    assert row.dso == pytest.approx(open_inv["amount_total"].sum() / invoiced_90 * 90, abs=0.01)


def test_inventory_and_dead_stock_at_last_month_end(engine, plan) -> None:
    """I6: value per warehouse and stock without movement > 180 days, at the last month end."""
    snaps = plan["snapshots"]
    snap_date = snaps.loc[snaps["snapshot_date"] <= plan["as_of"].isoformat(), "snapshot_date"].max()
    stock = snaps[snaps["snapshot_date"] == snap_date].copy()
    stock["age"] = (pd.Timestamp(snap_date) - pd.to_datetime(stock["last_move_date"])).dt.days
    names = dict(zip(plan["warehouses"]["warehouse_key"], plan["warehouses"]["name"]))
    exp = stock.groupby(stock["warehouse_key"].map(names))["value"].sum()
    end = date.fromisoformat(snap_date)
    got = ask(engine, plan, metrics=["valor_inventario"], by=["almacen"], start=end.replace(day=1), end=end)
    got = got.set_index("almacen")["valor_inventario"]
    assert ((got / exp) - 1).abs().max() <= 1e-4, pd.concat([exp, got], axis=1).to_string()
    dead = ask(engine, plan, metrics=["valor_sin_movimiento_180"], start=end.replace(day=1), end=end).iloc[0, 0]
    assert dead / stock.loc[stock["age"] > 180, "value"].sum() - 1 == pytest.approx(0, abs=1e-3)


def test_margin_erosion_by_quarter(engine, plan) -> None:
    """I2: the eroding category's quarterly margin."""
    cats = plan["categories"]
    sl = plan["sl"].merge(plan["products"][["product_key", "category_code"]], on="product_key")
    for code, name in zip(cats["category_code"], cats["name"]):
        if str(cats.loc[cats["category_code"] == code, "sim_margin_erosion"].iloc[0]) != "True":
            continue
        part = sl[sl["category_code"] == code]
        q = part["order_date"].str[:4] + "-T" + ((part["order_date"].str[5:7].astype(int) - 1) // 3 + 1).astype(str)
        exp = part.groupby(q)[["subtotal", "cost"]].sum()
        exp = 1 - exp["cost"] / exp["subtotal"]
        got = ask(engine, plan, metrics=["margen_pct"], by=["trimestre"], filters={"categoria": [name]})
        got = got.set_index("trimestre")["margen_pct"]
        assert (exp - got).abs().max() <= 1e-4, f"{name}: plan {exp.round(4).to_dict()} gold {got.round(4).to_dict()}"


def test_target_attainment_closed_months(engine, plan) -> None:
    """I9 input: attainment for the closed months of the plan year, per salesperson."""
    a = plan["as_of"]
    month = a.isoformat()[:7]
    so, t = plan["so"], plan["targets"]
    sales = so[(so["order_date"].str[:4] == str(a.year)) & (so["order_date"].str[:7] < month)]
    targets = t[(t["month"].str[:4] == str(a.year)) & (t["month"] < month)]
    exp = sales.groupby("salesperson_key")["amount_untaxed"].sum() / targets.groupby("salesperson_key")["target_amount"].sum()
    got = ask(engine, plan, metrics=["avance_meta_pct"], by=["vendedor"],
              start=date(a.year, 1, 1), end=a.replace(day=1) - timedelta(days=1))  # fmt: skip
    got.index = got.pop("vendedor").map(_name_to_key(plan))
    assert (exp - got["avance_meta_pct"]).abs().max() <= 1e-6


# ---------------------------------------------------------------------- insight functions I1-I9
# Insights resolve their periods against the data date, so these need gold's data date to equal
# the plan's report date (true for the demo as loaded).


@pytest.fixture(scope="module")
def ins(engine, plan) -> Insights:
    if engine.data_as_of != plan["as_of"]:
        pytest.skip(f"gold is as of {engine.data_as_of}, the answer key as of {plan['as_of']}")
    return Insights(engine)


@pytest.fixture(scope="module")
def customers() -> pd.DataFrame:
    return pd.read_csv(SCENARIO / "master/customers.csv", keep_default_na=False)


def _plan_monthly(plan: dict) -> pd.Series:
    so = plan["so"]
    return so.groupby(so["order_date"].str[:7])["amount_untaxed"].sum()


def test_i1_seasonality_and_growth(ins, plan) -> None:
    monthly = _plan_monthly(plan)
    full = monthly[monthly.index < plan["as_of"].isoformat()[:7]]
    m = full.index.str[5:7].astype(int)
    low, peak = full[m.isin([12, 1])].mean(), full[m.isin([9, 10, 11])].mean()
    last = full.index.max()[5:7]
    ytd = lambda y: monthly[(monthly.index.str[:4] == y) & (monthly.index.str[5:7] <= last)].sum()  # noqa: E731
    y = str(plan["as_of"].year)
    r = ins.seasonality_yoy()
    assert r.summary["low_vs_peak"] == pytest.approx(low / peak, abs=1e-6)
    assert r.summary["yoy_growth"] == pytest.approx(ytd(y) / ytd(str(int(y) - 1)) - 1, abs=1e-6)
    assert round(r.summary["low_vs_peak"], 2) == 0.75 and round(r.summary["yoy_growth"], 2) == 0.11


def test_i2_eroding_category(ins, plan) -> None:
    cats = plan["categories"]
    eroding = cats.loc[cats["sim_margin_erosion"].astype(str) == "True"]
    sl = plan["sl"].merge(plan["products"][["product_key", "category_code"]], on="product_key")
    part = sl[sl["category_code"] == eroding["category_code"].iloc[0]]
    q = part["order_date"].str[:4] + "-T" + ((part["order_date"].str[5:7].astype(int) - 1) // 3 + 1).astype(str)
    exp = part.groupby(q)[["subtotal", "cost"]].sum()
    exp = 1 - exp["cost"] / exp["subtotal"]
    r = ins.margin_trend()
    assert r.summary["worst"] == eroding["name"].iloc[0]
    assert r.summary["from_margin"] == pytest.approx(exp.iloc[0], abs=1e-4)
    assert r.summary["to_margin"] == pytest.approx(exp.iloc[-1], abs=1e-4)


def test_i3_pareto(ins, plan) -> None:
    gp = plan["sl"].assign(m=lambda d: d["subtotal"] - d["cost"]).groupby("product_key")["m"].sum()
    gp = gp.sort_values(ascending=False)
    n_top = round(len(gp) * 0.2)
    r = ins.pareto_products()
    assert r.summary["n_top"] == n_top
    assert r.summary["top_share"] == pytest.approx(gp.head(n_top).sum() / gp[gp > 0].sum(), abs=1e-4)


def test_i4_negative_margin_products(ins, plan) -> None:
    since = (plan["as_of"] - timedelta(days=90)).isoformat()
    recent = plan["sl"][plan["sl"]["order_date"] > since].assign(m=lambda d: d["subtotal"] - d["cost"])
    by_product = recent.groupby("product_key")["m"].sum()
    neg = by_product[by_product < 0]
    r = ins.negative_margin_products()
    assert set(r.rows["codigo"]) == set(neg.index)
    assert r.summary["loss"] == pytest.approx(neg.sum(), abs=1.0)  # line amounts round per document (round_globally)
    assert r.summary["negative_lines"] == int((recent["m"] < 0).sum())


def test_i5_heavy_discounter(ins, plan) -> None:
    sp = plan["salespeople"]
    heavy = sp.loc[sp["sim_discount_profile"] == "heavy", "name"].iloc[0]
    sl = plan["sl"].assign(m=lambda d: d["subtotal"] - d["cost"])
    key = sp.loc[sp["name"] == heavy, "salesperson_key"].iloc[0]
    mine, rest = sl[sl["salesperson_key"] == key], sl[sl["salesperson_key"] != key]
    gap = (mine["m"].sum() / mine["subtotal"].sum() - rest["m"].sum() / rest["subtotal"].sum()) * 100
    r = ins.discount_by_salesperson(period="todo")
    assert r.summary["top_discounter"] == heavy
    assert r.summary["revenue_rank"] == 1
    assert r.summary["margin_gap_pp"] == pytest.approx(gap, abs=0.01)


def test_i6_dead_stock_at_last_month_end(ins, plan) -> None:
    snaps = plan["snapshots"]
    snap_date = snaps.loc[snaps["snapshot_date"] <= plan["as_of"].isoformat(), "snapshot_date"].max()
    stock = snaps[snaps["snapshot_date"] == snap_date].copy()
    age = (pd.Timestamp(snap_date) - pd.to_datetime(stock["last_move_date"])).dt.days
    r = ins.dead_stock(as_of=date.fromisoformat(snap_date))
    assert r.summary["snapshot_date"] == date.fromisoformat(snap_date)
    assert r.summary["value"] / stock.loc[age > 180, "value"].sum() == pytest.approx(1, abs=1e-3)
    assert r.summary["inventory_value"] / stock["value"].sum() == pytest.approx(1, abs=1e-4)


def test_i7_aging_debtors_and_late_payers(ins, plan, customers) -> None:
    a = plan["as_of"].isoformat()
    so = plan["so"]
    open_inv = so[(so["payment_date"] == "") | (so["payment_date"] > a)].copy()
    open_inv["dpd"] = (pd.Timestamp(a) - pd.to_datetime(open_inv["due_date"])).dt.days
    names = dict(zip(customers["customer_key"], customers["name"]))
    debtors = open_inv[open_inv["dpd"] > 0].groupby(open_inv["customer_key"].map(names))["amount_total"].sum()

    r = ins.ar_aging(by="cliente")
    assert r.summary["over_90"] == pytest.approx(open_inv.loc[open_inv["dpd"] > 90, "amount_total"].sum(), abs=0.01)
    assert list(r.rows["cliente"].head(5)) == list(debtors.nlargest(5).index)

    late = ins.late_payers(top=10)
    behaviour = dict(zip(customers["name"], customers["sim_payment_behavior"]))
    assert {behaviour[c] for c in late.rows["cliente"]} <= {"chronic_late", "defaulter"}


def test_i8_churned_key_account(ins, plan, customers) -> None:
    churned = customers[(customers["sim_churn_date"] != "") & (customers["sim_churn_date"] <= plan["as_of"].isoformat())]
    r = ins.churned_customers()
    assert set(r.rows["cliente"]) == set(churned["name"])


def test_i9_last_closed_month_attainment(ins, plan) -> None:
    a = plan["as_of"]
    month = f"{(a.replace(day=1) - timedelta(days=1)):%Y-%m}"
    so, t = plan["so"], plan["targets"]
    sales = so[so["order_date"].str[:7] == month].groupby("salesperson_key")["amount_untaxed"].sum()
    exp = sales / t[t["month"] == month].groupby("salesperson_key")["target_amount"].sum()
    r = ins.sales_pacing(month=month)
    assert r.summary["closed"]
    got = r.rows.set_index(r.rows["vendedor"].map(_name_to_key(plan)))["avance_meta_pct"]
    assert (exp - got).abs().max() <= 1e-6
