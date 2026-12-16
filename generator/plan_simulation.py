"""Day-by-day transaction simulation (pure Python, deterministic).

Each working day, in the same order the Odoo loader will replay it:
  1. list-price revisions and supplier cost events
  2. purchase receipts arrive (company-wide average cost is updated)
  3. customers order; orders ship and are invoiced the same day, capped at stock on hand
  4. vendors on their weekly review day get replenishment purchase orders
  5. month end: stock snapshot

Because receipts happen before sales, each sales line's unit cost equals the
average cost Odoo will use for COGS when the invoice is posted.

All dates are local (America/Monterrey). The plan runs to a fixed horizon; the
loader replays it only up to the date it is given, so the plan does not depend
on the day it was created.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from generator import catalog
from generator.calendar_mx import is_working_day, next_working_day
from generator.config import PAYMENT_TERMS, TARGETS_DIR, TRANSACTIONS_DIR, ScenarioConfig
from generator.plan_master import _nice_price

log = logging.getLogger(__name__)

IVA = 0.16


def money(x: float) -> float:
    """Round to centavos the way Odoo's float_round does (HALF-UP).

    Odoo nudges the value by a tiny epsilon relative to its magnitude before
    rounding, so 3728.8349999999996 (float noise for 3728.835) rounds to .84.
    Python's round() is half-even and would give .83.
    """
    x = float(x)
    if x == 0:
        return 0.0
    normalized = x * 100
    epsilon = 2 ** (math.log2(abs(normalized)) - 52)
    normalized += math.copysign(epsilon, normalized)
    return float(Decimal(repr(normalized)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) / 100


def line_amount(qty: float, price: float, discount: float) -> float:
    """Unrounded line amount, computed in Odoo's order: discounted unit price first, then quantity."""
    return qty * (price * (1 - discount / 100.0))


def line_subtotal(qty: float, price: float, discount: float) -> float:
    """Rounded line subtotal, as Odoo stores it in price_subtotal."""
    return money(line_amount(qty, price, discount))


def _as_bool(s: pd.Series) -> np.ndarray:
    return s.astype(str).eq("True").to_numpy()


def _as_date(value: str) -> date | None:
    return date.fromisoformat(value) if value else None


def _first_working_day_of_month(d: date) -> bool:
    return d == next_working_day(d.replace(day=1))


def _is_month_end(d: date) -> bool:
    return next_working_day(d + timedelta(days=1)).month != d.month


@dataclass
class Plan:
    """All planned transactions. Every table is written as one CSV."""

    sales_orders: pd.DataFrame
    sales_lines: pd.DataFrame
    purchase_orders: pd.DataFrame
    purchase_lines: pd.DataFrame
    price_changes: pd.DataFrame
    stock_snapshots: pd.DataFrame
    lost_sales: pd.DataFrame
    targets: pd.DataFrame

    def tables(self) -> dict[str, pd.DataFrame]:
        return {k: v for k, v in vars(self).items() if k != "targets"}


class Simulator:
    def __init__(self, cfg: ScenarioConfig, master: dict[str, pd.DataFrame]) -> None:
        self.cfg, self.sim = cfg, cfg.sim
        # Separate random stream from the master plan, so tuning the simulation
        # never changes the master data.
        self.rng = np.random.default_rng(cfg.seed + 1)

        # ---- products ----
        prod = master["products"].reset_index(drop=True)
        self.prod = prod
        self.P = len(prod)
        self.p_index = {k: i for i, k in enumerate(prod["product_key"])}
        self.base_cost = prod["cost"].to_numpy(float)
        self.initial_margin = prod["initial_margin"].to_numpy(float)
        self.list_price = prod["list_price"].to_numpy(float).copy()
        self.slow = _as_bool(prod["sim_slow_mover"])
        self.erosion = _as_bool(prod["sim_margin_erosion"])
        self.trap = _as_bool(prod["sim_price_trap"])
        self.lead_days = prod["lead_days"].to_numpy(int)
        self.vendor_of = prod["vendor_key"].to_numpy()
        self.base_weight = prod["sim_revenue_share"].to_numpy(float)

        self.categories = [c.code for c in catalog.CATEGORIES]
        self.cat_products = {c: np.flatnonzero(prod["category_code"].to_numpy() == c) for c in self.categories}

        # Price-trap products: their supplier cost jumps above the list price
        # on a random date and the list price is never revised afterwards.
        lo, hi = self.sim.price_trap_window
        span = (hi - lo).days
        self.trap_date = {
            int(i): next_working_day(lo + timedelta(days=int(self.rng.integers(0, span))))
            for i in np.flatnonzero(self.trap)
        }
        self.trap_factor = np.ones(self.P)
        self.trap_active = np.zeros(self.P, dtype=bool)

        # ---- warehouses ----
        self.wh_keys = [w.key for w in cfg.warehouses]
        self.W = len(self.wh_keys)
        wh_share = np.array([w.demand_share for w in cfg.warehouses])

        # ---- state ----
        self.on_hand = np.zeros((self.P, self.W))
        self.on_order = np.zeros((self.P, self.W))
        self.last_move: dict[tuple[int, int], date] = {}
        for r in master["opening_stock"].itertuples():
            p, w = self.p_index[r.product_key], self.wh_keys.index(r.warehouse_key)
            self.on_hand[p, w] = r.qty
            self.last_move[(p, w)] = cfg.opening_stock_date
        self.avg_cost = self.base_cost.copy()
        self.demand_ewma = np.outer(prod["sim_daily_units"].to_numpy(float), wh_share)
        # Second moment of daily demand, for variability-based safety stock.
        # Initialised assuming lumpy demand (std = 4x the mean).
        self.demand_ewma_sq = self.demand_ewma**2 * 17
        self.receipts: dict[date, list[tuple[int, int, int, float]]] = {}

        # ---- customers ----
        cust = master["customers"].reset_index(drop=True)
        self.cust = cust
        team_wh = {t.key: self.wh_keys.index(t.warehouse_key) for t in cfg.teams}
        self.c_wh = cust["team_key"].map(team_wh).to_numpy()
        self.c_lambda = cust["sim_orders_per_month"].to_numpy(float) / self.sim.working_days_per_month
        self.c_size = cust["sim_order_size"].to_numpy(float)
        self.c_lines = cust[["sim_lines_min", "sim_lines_max"]].to_numpy(int)
        self.c_term_days = cust["payment_term_key"].map({k: d for k, (_, d) in PAYMENT_TERMS.items()}).to_numpy(int)
        self.c_behavior = cust["sim_payment_behavior"].to_numpy()
        self.c_active_from = [date.fromisoformat(x) for x in cust["sim_active_from"]]
        self.c_churn = [_as_date(x) for x in cust["sim_churn_date"]]
        self.c_key_segment = (cust["segment"] == "key").to_numpy()
        heavy = {s.key for s in cfg.salespeople if s.discount_profile == "heavy"}
        self.c_heavy = cust["salesperson_key"].isin(heavy).to_numpy()
        # Planted insight: the heavy discounter's customers buy more often.
        self.c_lambda = np.where(self.c_heavy, self.c_lambda * self.sim.heavy_volume_uplift, self.c_lambda)
        self.c_affinity = np.array([
            [float(dict(kv.split(":") for kv in a.split(";"))[c]) for c in self.categories]
            for a in cust["sim_category_affinity"]
        ])  # fmt: skip
        self.c_affinity /= self.c_affinity.sum(axis=1, keepdims=True)
        lo, hi = self.sim.defaulter_window
        self.c_default_start = {
            int(i): lo + timedelta(days=int(self.rng.integers(0, (hi - lo).days)))
            for i in np.flatnonzero(self.c_behavior == "defaulter")
        }

        # Line value calibrated so an average day (season 1, growth 1) sells base_daily_revenue.
        mean_lines = self.c_lines.mean(axis=1)
        noise_mean = math.exp(self.sim.line_value_sigma**2 / 2)
        expected = (self.c_lambda * mean_lines * self.c_size).sum() * noise_mean
        self.base_line_value = cfg.base_daily_revenue / expected

        # Vendors review stock weekly on a fixed weekday (Mon-Sat).
        self.vendor_weekday = {v.key: i % 6 for i, v in enumerate(catalog.VENDORS)}
        self.vendor_products = {v.key: np.flatnonzero(self.vendor_of == v.key) for v in catalog.VENDORS}

        # ---- outputs ----
        self.so_rows: list[dict] = []
        self.sl_rows: list[dict] = []
        self.po_rows: list[dict] = []
        self.pl_rows: list[dict] = []
        self.price_rows: list[dict] = []
        self.snap_rows: list[dict] = []
        self.lost_rows: list[dict] = []

    # ------------------------------------------------------------------ costs and prices

    def _months_since_start(self, d: date) -> int:
        s = self.cfg.history_start
        return (d.year - s.year) * 12 + d.month - s.month

    def supplier_price(self, d: date) -> np.ndarray:
        """Current supplier price per product (monthly inflation, erosion, traps)."""
        sim = self.sim
        price = self.base_cost * (1 + sim.annual_cost_inflation) ** (self._months_since_start(d) / 12)
        e0 = sim.erosion_start
        if d >= e0:
            months = min((d.year - e0.year) * 12 + d.month - e0.month + 1, sim.erosion_months)
            price = np.where(self.erosion, price * (1 + sim.erosion_monthly) ** months, price)
        return price * self.trap_factor

    def _price_events(self, d: date) -> None:
        sim = self.sim
        # Supplier cost jump on price-trap products (sized relative to today's list price).
        for p, when in self.trap_date.items():
            if when == d:
                current = self.supplier_price(d)[p]
                self.trap_factor[p] = self.list_price[p] * self.rng.uniform(1.05, 1.15) / current
                self.trap_active[p] = True

        def record(mask: np.ndarray, new_prices: np.ndarray, reason: str) -> None:
            for p in np.flatnonzero(mask & (new_prices > self.list_price)):
                self.list_price[p] = new_prices[p]
                self.price_rows.append({"date": d.isoformat(), "product_key": self.prod.at[p, "product_key"],
                                        "list_price": float(new_prices[p]), "reason": reason})  # fmt: skip

        # General revisions restore each product's original margin.
        if d.month in sim.price_revision_months and _first_working_day_of_month(d) and d > self.cfg.history_start:
            sp = self.supplier_price(d)
            target = np.array([_nice_price(x) for x in sp / (1 - self.initial_margin)])
            record(~self.erosion & ~self.trap_active, target, "general revision")
        # Herramienta eléctrica: one partial increase only.
        if d == next_working_day(sim.erosion_price_revision):
            target = np.array([_nice_price(x) for x in self.list_price * (1 + sim.erosion_price_increase)])
            record(self.erosion, target, "partial increase")

    # ------------------------------------------------------------------ purchasing

    def _receive(self, d: date) -> None:
        for p, w, qty, price in self.receipts.pop(d, []):
            total = self.on_hand[p].sum()
            self.avg_cost[p] = price if total <= 0 else (total * self.avg_cost[p] + qty * price) / (total + qty)
            self.on_hand[p, w] += qty
            self.on_order[p, w] -= qty
            self.last_move[(p, w)] = d

    def _create_po(self, d: date, vendor: str, w: int, lines: list[tuple[int, int]], sp: np.ndarray) -> None:
        lead = int(self.lead_days[lines[0][0]])
        receipt = next_working_day(d + timedelta(days=lead))
        due = receipt + timedelta(days=self.sim.vendor_payment_days)
        po_key = f"PO{len(self.po_rows) + 1:06d}"
        amount = 0.0
        for n, (p, qty) in enumerate(lines, start=1):
            price = round(float(sp[p]), 2)
            amount += qty * price
            self.pl_rows.append({"po_key": po_key, "line_no": n, "product_key": self.prod.at[p, "product_key"],
                                 "qty": qty, "price_unit": price})  # fmt: skip
            self.on_order[p, w] += qty
            self.receipts.setdefault(receipt, []).append((p, w, qty, price))
        pay = next_working_day(due)
        self.po_rows.append({
            "po_key": po_key, "vendor_key": vendor, "warehouse_key": self.wh_keys[w],
            "order_date": d.isoformat(), "receipt_date": receipt.isoformat(), "bill_date": receipt.isoformat(),
            "bill_due_date": due.isoformat(), "payment_date": pay.isoformat() if pay <= self.sim.horizon else "",
            "amount_untaxed": round(amount, 2),
        })  # fmt: skip

    def _replenish(self, d: date) -> None:
        sim = self.sim
        sp = self.supplier_price(d)
        bulk_day = d == next_working_day(sim.slow_mover_bulk_date)
        for vendor, products in self.vendor_products.items():
            review = self.vendor_weekday[vendor] == d.weekday()
            if not review and not bulk_day:
                continue
            lead = int(self.lead_days[products[0]])
            # Periodic review, order-up-to policy with safety stock:
            #   reorder point = mean demand over (lead + safety days) + z * std * sqrt(lead + review)
            #   order up to   = reorder point + mean demand over the review period
            rate = self.demand_ewma[products]
            std = np.sqrt(np.maximum(self.demand_ewma_sq[products] - rate**2, 0))
            safety = sim.service_z * std * math.sqrt(lead + sim.review_days)
            reorder_point = rate * (lead + sim.safety_days) + safety
            order_up_to = reorder_point + rate * sim.review_days
            for w in range(self.W):
                lines: list[tuple[int, int]] = []
                for j, p in enumerate(products):
                    position = self.on_hand[p, w] + self.on_order[p, w]
                    if bulk_day and self.slow[p]:
                        # Planted insight: a large purchase just before demand collapses.
                        qty = max(math.ceil(rate[j, w] * sim.slow_mover_bulk_days), 2 if w == 0 else 1)
                        lines.append((int(p), qty))
                    elif review and position < reorder_point[j, w]:
                        qty = math.ceil(order_up_to[j, w] - position)
                        if qty > 0:
                            lines.append((int(p), qty))
                if lines:
                    self._create_po(d, vendor, w, lines, sp)

    # ------------------------------------------------------------------ sales

    def _payment_date(self, c: int, invoice: date, due: date) -> date | None:
        sim, rng = self.sim, self.rng
        behavior = self.c_behavior[c]
        if behavior == "defaulter":
            if invoice >= self.c_default_start[c]:
                if rng.random() < sim.defaulter_unpaid_share:
                    return None
                offset = int(rng.integers(60, 151))
            else:
                offset = int(rng.integers(5, 31))
        else:
            lo, hi = {"on_time": sim.on_time_days, "slightly_late": sim.slightly_late_days,
                      "chronic_late": sim.chronic_late_days}[behavior]  # fmt: skip
            offset = int(rng.integers(lo, hi + 1))
        pay = next_working_day(max(invoice, due + timedelta(days=offset)))
        return pay if pay <= sim.horizon else None

    def _discount(self, c: int) -> float:
        sim, rng = self.sim, self.rng
        if self.c_heavy[c]:
            none_p, options = sim.heavy_no_discount, sim.heavy_discounts
        else:
            none_p = sim.key_no_discount if self.c_key_segment[c] else sim.normal_no_discount
            options = sim.normal_discounts
        return 0.0 if rng.random() < none_p else float(rng.choice(options))

    def _product_weights(self, d: date) -> dict[str, np.ndarray]:
        collapsed = d >= self.sim.slow_mover_collapse
        weights = {}
        for cat, idx in self.cat_products.items():
            w = self.base_weight[idx].copy()
            if collapsed:
                w[self.slow[idx]] *= self.sim.slow_mover_demand_factor
            weights[cat] = w / w.sum()
        return weights

    def _sales(self, d: date, weights: dict[str, np.ndarray]) -> np.ndarray:
        sim, rng = self.sim, self.rng
        season = sim.seasonality[d.month - 1]
        growth = (1 + sim.annual_growth) ** ((d - self.cfg.history_start).days / 365.25)
        day = sim.saturday_factor if d.weekday() == 5 else sim.weekday_factor
        active = np.array([
            self.c_active_from[c] <= d and (self.c_churn[c] is None or d < self.c_churn[c])
            for c in range(len(self.cust))
        ])  # fmt: skip
        n_orders = rng.poisson(self.c_lambda * season * growth * day * active)
        demand = np.zeros((self.P, self.W))

        for c in np.flatnonzero(n_orders):
            w = int(self.c_wh[c])
            for _ in range(int(n_orders[c])):
                n_lines = int(rng.integers(self.c_lines[c, 0], self.c_lines[c, 1] + 1))
                cats = rng.choice(len(self.categories), size=n_lines, p=self.c_affinity[c])
                chosen: set[int] = set()
                lines = []
                for ci in cats:
                    cat = self.categories[ci]
                    p = int(self.cat_products[cat][rng.choice(len(weights[cat]), p=weights[cat])])
                    if p in chosen:
                        continue
                    chosen.add(p)
                    value = self.base_line_value * self.c_size[c] * rng.lognormal(0, sim.line_value_sigma)
                    raw = value / self.list_price[p]
                    qty = math.floor(raw) + int(rng.random() < raw - math.floor(raw))  # unbiased rounding
                    if qty == 0:
                        continue
                    demand[p, w] += qty
                    available = math.floor(self.on_hand[p, w])
                    if available < qty:
                        self.lost_rows.append({"date": d.isoformat(), "customer_key": self.cust.at[c, "customer_key"],
                                               "product_key": self.prod.at[p, "product_key"],
                                               "warehouse_key": self.wh_keys[w], "qty_requested": qty,
                                               "qty_short": qty - available})  # fmt: skip
                        qty = available
                        if qty == 0:
                            continue
                    self.on_hand[p, w] -= qty
                    self.last_move[(p, w)] = d
                    lines.append((p, qty, self._discount(c)))
                if lines:
                    self._book_order(d, c, w, lines)
        return demand

    def _book_order(self, d: date, c: int, w: int, lines: list[tuple[int, int, float]]) -> None:
        order_key = f"SO{len(self.so_rows) + 1:06d}"
        # l10n_mx companies use tax rounding "round_globally": document totals are
        # rounded once on the unrounded sum of lines, so they can differ by a
        # centavo from the sum of the (individually rounded) line subtotals.
        untaxed = cost_total = 0.0
        for n, (p, qty, disc) in enumerate(lines, start=1):
            price = float(self.list_price[p])
            subtotal = line_subtotal(qty, price, disc)
            cost = money(qty * self.avg_cost[p])
            untaxed += line_amount(qty, price, disc)
            cost_total += cost
            self.sl_rows.append({
                "order_key": order_key, "line_no": n, "product_key": self.prod.at[p, "product_key"],
                "qty": qty, "price_unit": price, "discount": disc, "subtotal": subtotal,
                "unit_cost": round(float(self.avg_cost[p]), 4), "cost": cost,
            })  # fmt: skip
        due = d + timedelta(days=int(self.c_term_days[c]))
        pay = self._payment_date(c, d, due)
        order_time = time(8 + int(self.rng.integers(0, 10)), int(self.rng.integers(0, 60)))
        tax = money(untaxed * IVA)
        untaxed = money(untaxed)
        cust = self.cust.loc[c]
        self.so_rows.append({
            "order_key": order_key, "order_datetime": datetime.combine(d, order_time).isoformat(sep=" "),
            "order_date": d.isoformat(), "customer_key": cust["customer_key"],
            "salesperson_key": cust["salesperson_key"], "team_key": cust["team_key"],
            "warehouse_key": self.wh_keys[w], "payment_term_key": cust["payment_term_key"],
            "invoice_date": d.isoformat(), "due_date": due.isoformat(),
            "payment_date": pay.isoformat() if pay else "",
            "amount_untaxed": untaxed, "amount_tax": tax, "amount_total": money(untaxed + tax),
            "cost_total": money(cost_total), "n_lines": len(lines),
        })  # fmt: skip

    # ------------------------------------------------------------------ main loop

    def _snapshot(self, d: date) -> None:
        for p, w in zip(*np.nonzero(self.on_hand > 0), strict=True):
            qty = float(self.on_hand[p, w])
            last = self.last_move.get((int(p), int(w)))
            self.snap_rows.append({
                "snapshot_date": d.isoformat(), "product_key": self.prod.at[p, "product_key"],
                "warehouse_key": self.wh_keys[w], "qty": qty, "avg_cost": round(float(self.avg_cost[p]), 4),
                "value": round(qty * float(self.avg_cost[p]), 2), "last_move_date": last.isoformat() if last else "",
            })  # fmt: skip

    def run(self) -> Plan:
        d = self.cfg.history_start
        weights = self._product_weights(d)
        collapsed = False
        while d <= self.sim.horizon:
            if is_working_day(d):
                if not collapsed and d >= self.sim.slow_mover_collapse:
                    weights, collapsed = self._product_weights(d), True
                self._price_events(d)
                self._receive(d)
                demand = self._sales(d, weights)
                a = self.sim.demand_ewma_alpha
                self.demand_ewma = (1 - a) * self.demand_ewma + a * demand
                self.demand_ewma_sq = (1 - a) * self.demand_ewma_sq + a * demand**2
                self._replenish(d)
                if _is_month_end(d):
                    self._snapshot(d)
            d += timedelta(days=1)

        sales_orders = pd.DataFrame(self.so_rows)
        sales_lines = pd.DataFrame(self.sl_rows)
        return Plan(
            sales_orders=sales_orders,
            sales_lines=sales_lines,
            purchase_orders=pd.DataFrame(self.po_rows),
            purchase_lines=pd.DataFrame(self.pl_rows),
            price_changes=pd.DataFrame(self.price_rows, columns=["date", "product_key", "list_price", "reason"]),
            stock_snapshots=pd.DataFrame(self.snap_rows),
            lost_sales=pd.DataFrame(self.lost_rows, columns=["date", "customer_key", "product_key", "warehouse_key",
                                                             "qty_requested", "qty_short"]),
            targets=self._targets(sales_orders),
        )

    # ------------------------------------------------------------------ targets

    def _targets(self, orders: pd.DataFrame) -> pd.DataFrame:
        """Monthly target per salesperson: their 2025 season-adjusted run rate,
        grown at the target growth rate, times a personal stretch factor."""
        sim = self.sim
        o = orders.assign(month=pd.to_datetime(orders["order_date"]).dt.to_period("M"))
        monthly = o.groupby(["salesperson_key", "month"])["amount_untaxed"].sum().reset_index()
        first_year = monthly[monthly["month"].dt.year == self.cfg.history_start.year].copy()
        first_year["adj"] = first_year["amount_untaxed"] / first_year["month"].dt.month.map(
            lambda m: sim.seasonality[m - 1])
        baseline = first_year.groupby("salesperson_key")["adj"].mean()
        months = pd.period_range(self.cfg.history_start, sim.horizon, freq="M")
        team_of = {s.key: s.team_key for s in self.cfg.salespeople}
        # The pipeline matches targets to Odoo users by login (what a client's spreadsheet would use).
        login_of = {s.key: s.login for s in self.cfg.salespeople}
        heavy = {s.key for s in self.cfg.salespeople if s.discount_profile == "heavy"}
        rows = []
        for sp in baseline.index:
            stretch = 0.93 if sp in heavy else float(self.rng.uniform(0.97, 1.10))
            for m in months:
                years = (m.year - self.cfg.history_start.year) + (m.month - 1) / 12
                target = baseline[sp] * sim.seasonality[m.month - 1] * (1 + sim.target_growth) ** years * stretch
                rows.append({"month": str(m), "salesperson_key": sp, "salesperson_login": login_of[sp],
                             "team_key": team_of[sp],
                             "target_amount": round(target / sim.target_rounding) * sim.target_rounding})  # fmt: skip
        return pd.DataFrame(rows)


def build_plan(cfg: ScenarioConfig, master: dict[str, pd.DataFrame]) -> Plan:
    return Simulator(cfg, master).run()


def write_plan(plan: Plan, out_dir: Path = TRANSACTIONS_DIR, targets_dir: Path = TARGETS_DIR) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, df in plan.tables().items():
        df.to_csv(out_dir / f"{name}.csv", index=False, encoding="utf-8")
    targets_dir.mkdir(parents=True, exist_ok=True)
    plan.targets.to_csv(targets_dir / "targets_monthly.csv", index=False, encoding="utf-8")
    log.info("Wrote %d transaction tables to %s and targets to %s", len(plan.tables()), out_dir, targets_dir)


def read_plan(in_dir: Path = TRANSACTIONS_DIR, targets_dir: Path = TARGETS_DIR) -> Plan:
    names = ["sales_orders", "sales_lines", "purchase_orders", "purchase_lines", "price_changes",
             "stock_snapshots", "lost_sales"]  # fmt: skip
    missing = [n for n in names if not (in_dir / f"{n}.csv").exists()]
    if missing:
        raise FileNotFoundError(f"Missing plan files {missing} in {in_dir}. Run plan-tx first.")
    frames = {n: pd.read_csv(in_dir / f"{n}.csv", keep_default_na=False) for n in names}
    return Plan(**frames, targets=pd.read_csv(targets_dir / "targets_monthly.csv"))
