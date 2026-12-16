"""Reconcile the transactions in Odoo against the plan, up to the loaded date (read-only).

This is the generator's quality gate: if these match, the analytics layer can
later be validated against the same plan.
"""

from __future__ import annotations

import pandas as pd

from check_odoo import Check
from common.odoo_client import OdooClient
from generator.load_transactions import LOADED_UNTIL_PARAM, UTC_OFFSET
from generator.plan_simulation import Plan


def _status(diff: float, tol: float) -> str:
    return "OK" if abs(diff) <= tol else "FAIL"


def verify_transactions(client: OdooClient, master: dict[str, pd.DataFrame], plan: Plan) -> list[Check]:
    rows = client.search_read("ir.config_parameter", [("key", "=", LOADED_UNTIL_PARAM)], ["value"])
    if not rows:
        return [Check("Transactions loaded", "FAIL", "nothing loaded yet")]
    until = rows[0]["value"]
    results = [Check("Loaded until", "OK", until)]

    so = plan.sales_orders[plan.sales_orders["order_date"] <= until]
    po = plan.purchase_orders[plan.purchase_orders["order_date"] <= until]

    # ---- counts ----
    n_so = client.execute("sale.order", "search_count", [("client_order_ref", "!=", False), ("state", "=", "sale")])
    results.append(Check("Sales orders confirmed", _status(n_so - len(so), 0), f"{n_so:,} / {len(so):,}"))
    n_po = client.execute("purchase.order", "search_count", [("partner_ref", "!=", False), ("state", "=", "purchase")])
    results.append(Check("Purchase orders confirmed", _status(n_po - len(po), 0), f"{n_po:,} / {len(po):,}"))

    # ---- invoiced revenue per month (exact, per-line rounding matches) ----
    inv = pd.DataFrame(client.search_read(
        "account.move", [("move_type", "=", "out_invoice"), ("state", "=", "posted")],
        ["invoice_date", "invoice_date_due", "amount_untaxed", "amount_total", "amount_residual", "invoice_origin"],
    ))  # fmt: skip
    results.append(Check("Customer invoices posted", _status(len(inv) - len(so), 0), f"{len(inv):,} / {len(so):,}"))
    if len(inv):
        odoo_m = inv.assign(m=inv["invoice_date"].str[:7]).groupby("m")["amount_untaxed"].sum()
        plan_m = so.assign(m=so["order_date"].str[:7]).groupby("m")["amount_untaxed"].sum()
        diff = (odoo_m - plan_m).fillna(odoo_m).fillna(-plan_m)
        worst = diff.abs().max()
        results.append(Check("Invoiced revenue per month (untaxed)", _status(worst, 0.005),
                             f"total {odoo_m.sum():,.2f} / {plan_m.sum():,.2f}, worst month diff {worst:,.2f}"))  # fmt: skip
        tax_diff = inv["amount_total"].sum() - so["amount_total"].sum()
        results.append(Check("Invoiced total incl. IVA", _status(tax_diff, 0.005), f"diff {tax_diff:,.2f}"))

        # Due dates follow the payment terms
        plan_due = dict(zip(so["order_key"], so["due_date"], strict=True))
        refs = {r["name"]: r["client_order_ref"] for r in client.search_read(
            "sale.order", [("client_order_ref", "!=", False)], ["name", "client_order_ref"])}
        inv["order_key"] = inv["invoice_origin"].map(refs)
        bad_due = (inv["invoice_date_due"] != inv["order_key"].map(plan_due)).sum()
        results.append(Check("Invoice due dates", _status(bad_due, 0), f"{bad_due} mismatches"))

        # Accounts receivable at the loaded date
        open_plan = so[(so["payment_date"] == "") | (so["payment_date"] > until)]
        ar_odoo = inv["amount_residual"].sum()
        ar_plan = open_plan["amount_total"].sum()
        results.append(Check("Accounts receivable (open invoices)", _status(ar_odoo - ar_plan, 0.005),
                             f"{ar_odoo:,.2f} / {ar_plan:,.2f} ({(inv['amount_residual'] > 0).sum():,} / {len(open_plan):,} invoices)"))  # fmt: skip

    # ---- margin: SO line cost (sale_margin) vs plan cost ----
    lines = pd.DataFrame(client.search_read(
        "sale.order.line", [("order_id.client_order_ref", "!=", False)], ["product_uom_qty", "purchase_price", "price_subtotal"]))
    if len(lines):
        cost_odoo = (lines["product_uom_qty"] * lines["purchase_price"]).sum()
        cost_plan = so["cost_total"].sum()
        rel = cost_odoo / cost_plan - 1
        results.append(Check("Cost of sales (SO line cost vs plan)", "OK" if abs(rel) <= 0.0001 else "FAIL",
                             f"{cost_odoo:,.2f} / {cost_plan:,.2f} ({rel:+.3%})"))  # fmt: skip

    # ---- stock on hand per warehouse vs plan (opening + receipts - deliveries) ----
    received = plan.purchase_lines.merge(po[po["receipt_date"] <= until][["po_key", "warehouse_key"]], on="po_key")
    delivered = plan.sales_lines.merge(so[["order_key", "warehouse_key"]], on="order_key")
    expected = (
        master["opening_stock"].groupby("warehouse_key")["qty"].sum()
        .add(received.groupby("warehouse_key")["qty"].sum(), fill_value=0)
        .sub(delivered.groupby("warehouse_key")["qty"].sum(), fill_value=0)
    )  # fmt: skip
    code_to_key = {w.code: w.warehouse_key for w in master["warehouses"].itertuples()}
    for w in client.search_read("stock.warehouse", [], ["code", "lot_stock_id"]):
        key = code_to_key.get(w["code"])
        if key is None:
            continue
        quants = client.search_read("stock.quant", [("location_id", "child_of", w["lot_stock_id"][0])], ["quantity"])
        qty = sum(q["quantity"] for q in quants)
        results.append(Check(f"Stock on hand {w['code']}", _status(qty - expected.get(key, 0), 0.5),
                             f"{qty:,.0f} / {expected.get(key, 0):,.0f}"))  # fmt: skip

    # ---- dates: nothing stamped after the loaded date ----
    limit_utc = (pd.Timestamp(until) + pd.Timedelta(days=1) + UTC_OFFSET).strftime("%Y-%m-%d %H:%M:%S")
    late = {
        "sale.order.date_order": client.execute("sale.order", "search_count", [("date_order", ">=", limit_utc)]),
        "stock.picking.date_done": client.execute("stock.picking", "search_count", [("date_done", ">=", limit_utc)]),
        "stock.move.date": client.execute("stock.move", "search_count", [("state", "=", "done"), ("date", ">=", limit_utc)]),
        "purchase.order.date_approve": client.execute("purchase.order", "search_count", [("date_approve", ">=", limit_utc)]),
        "account.move.date": client.execute("account.move", "search_count", [("date", ">", until)]),
    }  # fmt: skip
    bad = {k: v for k, v in late.items() if v}
    results.append(Check("No dates after the loaded date", "OK" if not bad else "FAIL",
                         "all backdated" if not bad else ", ".join(f"{k} {v}" for k, v in bad.items())))  # fmt: skip

    n_pay = client.execute("account.payment", "search_count", [("partner_type", "=", "customer"), ("state", "!=", "canceled")])
    paid_plan = ((so["payment_date"] != "") & (so["payment_date"] <= until)).sum()
    results.append(Check("Customer payments", _status(n_pay - paid_plan, 0), f"{n_pay:,} / {paid_plan:,}"))

    results.extend(_verify_payables(client, po, until))
    return results


def _verify_payables(client: OdooClient, po: pd.DataFrame, until: str) -> list[Check]:
    """Vendor bills and payments. The loader bills all POs received on a day in one
    action_create_invoice call, which merges them into one bill per vendor and day."""
    results: list[Check] = []
    received = po[po["receipt_date"] <= until]
    bills_plan = received.groupby(["vendor_key", "receipt_date"], as_index=False).agg(
        amount_untaxed=("amount_untaxed", "sum"), bill_due_date=("bill_due_date", "first"),
        payment_date=("payment_date", "first"))  # fmt: skip

    bills = pd.DataFrame(client.search_read(
        "account.move", [("move_type", "=", "in_invoice"), ("state", "=", "posted")],
        ["invoice_date", "invoice_date_due", "amount_untaxed", "amount_residual", "payment_state"],
    ))  # fmt: skip
    results.append(Check("Vendor bills posted", _status(len(bills) - len(bills_plan), 0),
                         f"{len(bills):,} / {len(bills_plan):,}"))  # fmt: skip
    not_billed = client.execute("purchase.order", "search_count",
                                [("partner_ref", "!=", False), ("invoice_status", "=", "to invoice")])  # fmt: skip
    results.append(Check("Received POs left unbilled", _status(not_billed, 0), f"{not_billed:,}"))
    if not len(bills):
        return results

    # Billed purchases per month (untaxed): bill date = receipt date.
    odoo_m = bills.assign(m=bills["invoice_date"].str[:7]).groupby("m")["amount_untaxed"].sum()
    plan_m = bills_plan.assign(m=bills_plan["receipt_date"].str[:7]).groupby("m")["amount_untaxed"].sum()
    diff = (odoo_m - plan_m).fillna(odoo_m).fillna(-plan_m)
    worst = diff.abs().max()
    results.append(Check("Billed purchases per month (untaxed)", _status(worst, 0.01),
                         f"total {odoo_m.sum():,.2f} / {plan_m.sum():,.2f}, worst month diff {worst:,.2f}"))  # fmt: skip

    expected_pairs = set(zip(bills_plan["receipt_date"], bills_plan["bill_due_date"], strict=True))
    bad_due = sum((d, due) not in expected_pairs for d, due in zip(bills["invoice_date"], bills["invoice_date_due"], strict=True))
    results.append(Check("Vendor bill dates / due dates", _status(bad_due, 0), f"{bad_due} mismatches"))

    # Accounts payable at the loaded date (untaxed, so it compares with the plan exactly).
    open_plan = bills_plan[(bills_plan["payment_date"] == "") | (bills_plan["payment_date"] > until)]
    open_odoo = bills[bills["payment_state"] == "not_paid"]
    ap_diff = open_odoo["amount_untaxed"].sum() - open_plan["amount_untaxed"].sum()
    results.append(Check("Accounts payable (open bills, untaxed)", _status(ap_diff, 0.01) if len(open_odoo) == len(open_plan) else "FAIL",
                         f"{open_odoo['amount_untaxed'].sum():,.2f} / {open_plan['amount_untaxed'].sum():,.2f} "
                         f"({len(open_odoo):,} / {len(open_plan):,} bills, residual {open_odoo['amount_residual'].sum():,.2f} incl. IVA)"))  # fmt: skip

    n_pay = client.execute("account.payment", "search_count", [("partner_type", "=", "supplier"), ("state", "!=", "canceled")])
    paid_plan = len(bills_plan) - len(open_plan)
    results.append(Check("Vendor payments", _status(n_pay - paid_plan, 0), f"{n_pay:,} / {paid_plan:,}"))
    return results
