"""Expected KPIs from the plan, as of a date, plus checks that each planted insight shows.

These numbers are the "answer key": after loading, Odoo (and later the
dashboards) must reproduce them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from check_odoo import Check
from generator.config import ScenarioConfig
from generator.plan_simulation import Plan

AGING_BUCKETS = [(-10_000, 0, "Al corriente"), (1, 30, "1-30"), (31, 60, "31-60"), (61, 90, "61-90"),
                 (91, 10_000, "90+")]  # fmt: skip
STOCK_AGE_BUCKETS = [(0, 30, "0-30"), (31, 90, "31-90"), (91, 180, "91-180"), (181, 100_000, "180+")]


@dataclass
class Report:
    text: str
    checks: list[Check]


def _bucket(days: pd.Series, buckets: list[tuple[int, int, str]]) -> pd.Series:
    out = pd.Series("", index=days.index)
    for lo, hi, label in buckets:
        out[(days >= lo) & (days <= hi)] = label
    return out


def _fmt_m(x: float) -> str:
    return f"{x / 1e6:,.2f}M"


def build_report(cfg: ScenarioConfig, master: dict[str, pd.DataFrame], plan: Plan, as_of: date) -> Report:
    a = as_of.isoformat()
    checks: list[Check] = []
    out: list[str] = [f"PLAN REPORT as of {a}", ""]

    products = master["products"][["product_key", "name", "category_code", "sim_slow_mover", "sim_price_trap"]]
    customers = master["customers"][["customer_key", "name", "segment", "sim_payment_behavior", "sim_churn_date"]]
    so = plan.sales_orders[plan.sales_orders["order_date"] <= a].copy()
    sl = plan.sales_lines.merge(so[["order_key", "order_date", "salesperson_key", "customer_key"]], on="order_key")
    sl = sl.merge(products, on="product_key")
    sl["margin"] = sl["subtotal"] - sl["cost"]
    so["month"] = so["order_date"].str[:7]
    so["year"] = so["order_date"].str[:4]
    po = plan.purchase_orders[plan.purchase_orders["order_date"] <= a]

    # ---------------- volume ----------------
    lost = plan.lost_sales[plan.lost_sales["date"] <= a]
    fill = 1 - len(lost) / (len(sl) + len(lost))
    out += [
        "VOLUME",
        f"  Sales orders {len(so):,}  lines {len(sl):,}  purchase orders {len(po):,}  "
        f"price changes {int((plan.price_changes['date'] <= a).sum()):,}",
        f"  Line fill rate {fill:.1%} ({len(lost):,} lines short of stock)",
    ]
    by_year = so.groupby("year").agg(revenue=("amount_untaxed", "sum"), cost=("cost_total", "sum"), orders=("order_key", "size"))
    for y, r in by_year.iterrows():
        out.append(f"  {y}: revenue {_fmt_m(r.revenue)} MXN, gross margin {1 - r.cost / r.revenue:.1%}, {int(r.orders):,} orders")
    est_min = (len(so) * 0.25 + len(po) * 0.4) / 60
    out.append(f"  Estimated Odoo load time: ~{est_min:.0f} min")
    checks.append(Check("Line fill rate >= 93%", "OK" if fill >= 0.93 else "WARN", f"{fill:.1%}"))

    # ---------------- monthly ----------------
    monthly = so.groupby("month").agg(revenue=("amount_untaxed", "sum"), cost=("cost_total", "sum"))
    monthly["gm"] = 1 - monthly["cost"] / monthly["revenue"]
    out += ["", "MONTHLY (revenue MXN M / gross margin)"]
    out += [f"  {m}  {r.revenue / 1e6:6.2f}  {r.gm:6.1%}" for m, r in monthly.iterrows()]

    full = monthly[monthly.index < a[:7]]
    m_of = full.index.str[5:7].astype(int)
    low = full[m_of.isin([12, 1])]["revenue"].mean()
    peak = full[m_of.isin([9, 10, 11])]["revenue"].mean()
    checks.append(Check("Seasonality: Dec/Jan vs Sep-Nov", "OK" if low / peak < 0.85 else "WARN", f"{low / peak:.0%}"))

    cur_year, prev_year = str(as_of.year), str(as_of.year - 1)
    last_full_month = full.index.max()[5:7] if len(full) else "12"
    ytd = lambda y: so[(so["year"] == y) & (so["month"].str[5:7] <= last_full_month)]["amount_untaxed"].sum()  # noqa: E731
    if ytd(prev_year):
        growth = ytd(cur_year) / ytd(prev_year) - 1
        checks.append(Check(f"YoY growth {cur_year} vs {prev_year} (to month {last_full_month})",
                            "OK" if growth >= 0.05 else "WARN", f"{growth:+.1%}"))  # fmt: skip

    # ---------------- margin insights ----------------
    sl["quarter"] = sl["order_date"].str[:4] + "Q" + ((sl["order_date"].str[5:7].astype(int) - 1) // 3 + 1).astype(str)
    cat_q = sl.groupby(["category_code", "quarter"])[["subtotal", "cost"]].sum()
    cat_q["gm"] = 1 - cat_q["cost"] / cat_q["subtotal"]
    hel = cat_q.loc["HEL", "gm"]
    out += ["", "HERRAMIENTA ELÉCTRICA margin by quarter: " + ", ".join(f"{q} {v:.1%}" for q, v in hel.items())]
    drop = hel.iloc[0] - hel.iloc[-1]
    checks.append(Check("Margin erosion in Herramienta eléctrica", "OK" if drop >= 0.10 else "WARN",
                        f"{hel.iloc[0]:.1%} -> {hel.iloc[-1]:.1%}"))  # fmt: skip

    gp = sl.groupby("product_key")["margin"].sum().sort_values(ascending=False)
    top = gp.head(round(len(gp) * 0.2)).sum() / gp[gp > 0].sum()
    out.append(f"PARETO: top 20% of products ({round(len(gp) * 0.2)}) = {top:.1%} of gross profit")
    checks.append(Check("Top 20% products ~80% of gross profit", "OK" if 0.70 <= top <= 0.90 else "WARN", f"{top:.1%}"))

    recent = sl[sl["order_date"] > (as_of - timedelta(days=90)).isoformat()]
    neg_lines = recent[recent["margin"] < 0]
    neg_products = recent.groupby("product_key")["margin"].sum()
    neg_products = neg_products[neg_products < 0]
    traps = set(products.loc[products["sim_price_trap"].astype(str) == "True", "product_key"])
    out.append(f"NEGATIVE MARGIN (last 90 days): {len(neg_lines):,} lines, {len(neg_products)} products "
               f"({len(traps & set(neg_products.index))} of them price traps), loss {neg_products.sum():,.0f} MXN")  # fmt: skip
    checks.append(Check("Margin-negative products (last 90 days)", "OK" if len(traps & set(neg_products.index)) >= 5 else "WARN",
                        f"{len(neg_products)} products"))  # fmt: skip

    # ---------------- salespeople ----------------
    sp = sl.assign(gross=sl["qty"] * sl["price_unit"]).groupby("salesperson_key").agg(
        revenue=("subtotal", "sum"), gross=("gross", "sum"), margin=("margin", "sum"))
    sp["discount"] = 1 - sp["revenue"] / sp["gross"]
    sp["gm"] = sp["margin"] / sp["revenue"]
    sp = sp.sort_values("revenue", ascending=False)
    out += ["", "SALESPEOPLE (revenue / avg discount / gross margin)"]
    out += [f"  {k:<12} {_fmt_m(r.revenue):>9}  {r.discount:5.1%}  {r.gm:5.1%}" for k, r in sp.iterrows()]
    heavy = next(s.key for s in cfg.salespeople if s.discount_profile == "heavy")
    others_gm = sp.drop(heavy)["margin"].sum() / sp.drop(heavy)["revenue"].sum()
    gap = others_gm - sp.loc[heavy, "gm"]
    checks.append(Check(f"Heavy discounter {heavy}: margin gap vs others", "OK" if gap >= 0.05 else "WARN", f"{gap * 100:.1f} pts"))
    rank = list(sp.index).index(heavy) + 1
    checks.append(Check(f"Heavy discounter {heavy}: revenue rank", "OK" if rank <= 2 else "WARN", f"#{rank} of {len(sp)}"))

    # ---------------- targets ----------------
    t = plan.targets[plan.targets["month"] < a[:7]]
    t_year = t[t["month"].str[:4] == cur_year].groupby("salesperson_key")["target_amount"].sum()
    s_year = so[(so["year"] == cur_year) & (so["month"] < a[:7])].groupby("salesperson_key")["amount_untaxed"].sum()
    att = (s_year / t_year).sort_values()
    out += ["", f"TARGET ATTAINMENT {cur_year} (closed months): " + ", ".join(f"{k} {v:.0%}" for k, v in att.items())]
    checks.append(Check("Target attainment spread (some miss, some hit)", "OK" if att.min() < 0.97 and att.max() > 1.0 else "WARN",
                        f"{att.min():.0%} - {att.max():.0%}"))  # fmt: skip

    # ---------------- inventory ----------------
    snaps = plan.stock_snapshots
    snap_date = snaps.loc[snaps["snapshot_date"] <= a, "snapshot_date"].max()
    stock = snaps[snaps["snapshot_date"] == snap_date].merge(products, on="product_key")
    stock["age_days"] = (pd.Timestamp(snap_date) - pd.to_datetime(stock["last_move_date"])).dt.days
    stock["bucket"] = _bucket(stock["age_days"], STOCK_AGE_BUCKETS)
    total = stock["value"].sum()
    out += ["", f"INVENTORY at {snap_date}: value {_fmt_m(total)} MXN"]
    out += [f"  by warehouse: " + ", ".join(f"{k} {_fmt_m(v)}" for k, v in stock.groupby("warehouse_key")["value"].sum().items())]
    out += [f"  aged (days since last movement): " + ", ".join(
        f"{b} {_fmt_m(stock.loc[stock['bucket'] == b, 'value'].sum())}" for _, _, b in STOCK_AGE_BUCKETS)]
    slow = stock[stock["sim_slow_mover"].astype(str) == "True"]
    slow_old = slow[slow["age_days"] > 180]["value"].sum()
    old_all = stock[stock["age_days"] > 180]["value"].sum()
    out.append(f"  slow movers: {_fmt_m(slow['value'].sum())} on hand, {_fmt_m(slow_old)} with no movement > 180 days")
    month_cogs = sl[sl["order_date"] > (as_of - timedelta(days=90)).isoformat()]["cost"].sum() / 3
    out.append(f"  days of inventory (last 90 days COGS): {total / (month_cogs / 30):.0f}")
    checks.append(Check("Dead stock (>180 days) is mostly slow movers", "OK" if slow_old >= 0.5 * old_all and slow_old > 500_000 else "WARN",
                        f"{_fmt_m(slow_old)} of {_fmt_m(old_all)}"))  # fmt: skip

    # ---------------- receivables ----------------
    inv = so[["order_key", "customer_key", "invoice_date", "due_date", "payment_date", "amount_total"]].copy()
    open_inv = inv[(inv["payment_date"] == "") | (inv["payment_date"] > a)].copy()
    open_inv["days_past_due"] = (pd.Timestamp(a) - pd.to_datetime(open_inv["due_date"])).dt.days
    open_inv["bucket"] = _bucket(open_inv["days_past_due"], AGING_BUCKETS)
    ar = open_inv["amount_total"].sum()
    sales_90 = inv[inv["invoice_date"] > (as_of - timedelta(days=90)).isoformat()]["amount_total"].sum()
    dso = ar / sales_90 * 90
    out += ["", f"ACCOUNTS RECEIVABLE as of {a}: {_fmt_m(ar)} MXN (incl. IVA), DSO {dso:.0f} days"]
    out += ["  aging: " + ", ".join(f"{b} {_fmt_m(open_inv.loc[open_inv['bucket'] == b, 'amount_total'].sum())}"
                                    for *_, b in AGING_BUCKETS)]  # fmt: skip
    paid = inv[(inv["payment_date"] != "") & (inv["payment_date"] <= a)].merge(customers, on="customer_key")
    paid["days_late"] = (pd.to_datetime(paid["payment_date"]) - pd.to_datetime(paid["due_date"])).dt.days
    behaviour = paid.groupby("sim_payment_behavior")["days_late"].mean()
    out.append("  avg days paid after due date, by hidden behaviour: " + ", ".join(f"{k} {v:.0f}" for k, v in behaviour.items()))
    top_debtors = open_inv[open_inv["days_past_due"] > 0].merge(customers, on="customer_key").groupby("name")["amount_total"].sum().nlargest(5)
    out += ["  top overdue debtors: " + "; ".join(f"{n} {_fmt_m(v)}" for n, v in top_debtors.items())]
    over90 = open_inv[open_inv["days_past_due"] > 90].merge(customers, on="customer_key")
    defaulters_90 = over90[over90["sim_payment_behavior"] == "defaulter"]["amount_total"].sum()
    checks.append(Check("Chronic late payers pay 40+ days late", "OK" if behaviour.get("chronic_late", 0) >= 40 else "WARN",
                        f"{behaviour.get('chronic_late', 0):.0f} days"))  # fmt: skip
    checks.append(Check("90+ bucket driven by defaulters", "OK" if defaulters_90 >= 0.5 * over90["amount_total"].sum() > 0 else "WARN",
                        f"{_fmt_m(defaulters_90)} of {_fmt_m(over90['amount_total'].sum())}"))  # fmt: skip

    # ---------------- churn ----------------
    churned = customers[customers["sim_churn_date"] != ""]
    for c in churned.itertuples():
        cd = date.fromisoformat(c.sim_churn_date)
        if cd > as_of:
            continue
        before = so[(so["customer_key"] == c.customer_key) & (so["order_date"] < c.sim_churn_date)
                    & (so["order_date"] >= (cd - timedelta(days=180)).isoformat())]["amount_untaxed"].sum()
        after = so[(so["customer_key"] == c.customer_key) & (so["order_date"] >= c.sim_churn_date)]["amount_untaxed"].sum()
        out.append(f"\nCHURN: {c.name} - 6 months before {c.sim_churn_date}: {_fmt_m(before)}, after: {_fmt_m(after)}")
        checks.append(Check("Churned key account stops buying", "OK" if after == 0 and before > 0 else "WARN", c.name))

    return Report(text="\n".join(out), checks=checks)
