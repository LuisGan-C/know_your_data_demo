"""Replay the transaction plan into the LOCAL demo Odoo, day by day (writes!).

Per working day, in the same order as the simulation:
  1. list-price changes
  2. purchase receipts validated, vendor bills created and posted
  3. sales orders created, confirmed, delivered, invoiced and posted
  4. customer and vendor payments registered
  5. purchase orders placed today created and confirmed

Dates Odoo stamps with "now" are written back (see docs/phase2-spike-backdating.md).
Every step looks at Odoo's current state first, so a crashed run can simply be
restarted. The last fully loaded day is stored in ir.config_parameter.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

import pandas as pd

from common.odoo_client import OdooClient
from generator.calendar_mx import working_days
from generator.config import XMLID_MODULE, ScenarioConfig
from generator.plan_simulation import Plan

log = logging.getLogger(__name__)

LOADED_UNTIL_PARAM = f"{XMLID_MODULE}.loaded_until"
UTC_OFFSET = timedelta(hours=6)  # America/Monterrey has been UTC-6 all year since 2022
RECEIPT_TIME = "09:00:00"
DELIVERY_TIME = "16:00:00"
PO_TIME = "18:00:00"


class LoadError(RuntimeError):
    """Odoo diverged from the plan (e.g. not enough stock to deliver)."""


def to_utc(local: str) -> str:
    """'YYYY-MM-DD HH:MM:SS' local Monterrey time -> UTC string for Odoo."""
    return (datetime.fromisoformat(local) + UTC_OFFSET).strftime("%Y-%m-%d %H:%M:%S")


def _ids_by_xmlid(client: OdooClient, model: str, prefix: str) -> dict[str, int]:
    rows = client.search_read(
        "ir.model.data",
        [("module", "=", XMLID_MODULE), ("model", "=", model), ("name", "=like", f"{prefix}_%")],
        ["name", "res_id"],
    )
    return {r["name"][len(prefix) + 1 :]: r["res_id"] for r in rows}


class TransactionLoader:
    def __init__(self, client: OdooClient, cfg: ScenarioConfig, master: dict[str, pd.DataFrame], plan: Plan) -> None:
        self.c = client
        self.cfg = cfg
        X = client.execute

        # ---- plan key -> Odoo id maps (external IDs use lower-case keys) ----
        self.customers = _ids_by_xmlid(client, "res.partner", "customer")
        self.vendors = _ids_by_xmlid(client, "res.partner", "vendor")
        self.users = _ids_by_xmlid(client, "res.users", "user")
        self.teams = _ids_by_xmlid(client, "crm.team", "team")
        self.warehouses = _ids_by_xmlid(client, "stock.warehouse", "wh")
        self.terms = _ids_by_xmlid(client, "account.payment.term", "term")
        tmpl = _ids_by_xmlid(client, "product.template", "product")
        variants = client.search_read("product.product", [("product_tmpl_id", "in", list(tmpl.values()))],
                                      ["product_tmpl_id"])  # fmt: skip
        by_tmpl = {v["product_tmpl_id"][0]: v["id"] for v in variants}
        self.templates = {k: v for k, v in tmpl.items()}
        self.products = {k: by_tmpl[v] for k, v in tmpl.items()}
        types = client.search_read("stock.picking.type", [("code", "=", "incoming")], ["warehouse_id"])
        incoming = {t["warehouse_id"][0]: t["id"] for t in types if t["warehouse_id"]}
        self.incoming_type = {k: incoming[v] for k, v in self.warehouses.items()}
        self._X = X

        # ---- plan indexed by date ----
        so = plan.sales_orders
        self.so_by_date = {d: g for d, g in so.groupby("order_date")}
        self.so_lines = {k: g.sort_values("line_no") for k, g in plan.sales_lines.groupby("order_key")}
        self.so_pay_by_date = so[so["payment_date"] != ""].groupby("payment_date")["order_key"].apply(list).to_dict()
        po = plan.purchase_orders
        self.po_by_date = {d: g for d, g in po.groupby("order_date")}
        self.po_by_receipt = po.groupby("receipt_date")["po_key"].apply(list).to_dict()
        self.po_due = dict(zip(po["po_key"], po["bill_due_date"], strict=True))
        self.po_lines = {k: g.sort_values("line_no") for k, g in plan.purchase_lines.groupby("po_key")}
        self.po_pay_by_date = po[po["payment_date"] != ""].groupby("payment_date")["po_key"].apply(list).to_dict()
        self.prices_by_date = {d: g for d, g in plan.price_changes.groupby("date")}
        self.stats: dict[str, int] = defaultdict(int)

    # ------------------------------------------------------------------ helpers

    def _key(self, plan_key: str) -> str:
        return plan_key.lower().replace("-", "_")

    def _validate_pickings(self, picking_ids: list[int], what: str) -> None:
        if not picking_ids:
            return
        res = self._X("stock.picking", "button_validate", picking_ids)
        if isinstance(res, dict) and res.get("res_model"):
            states = self.c.search_read("stock.picking", [("id", "in", picking_ids), ("state", "!=", "done")],
                                        ["name", "state", "origin"])  # fmt: skip
            raise LoadError(f"Validating {what} opened wizard '{res.get('res_model')}' (stock differs from the plan?). "
                            f"Pending pickings: {states[:10]}")  # fmt: skip

    def _fix_picking_dates(self, picking_ids: list[int], stamp_utc: str) -> None:
        if not picking_ids:
            return
        self._X("stock.picking", "write", picking_ids, {"date_done": stamp_utc, "scheduled_date": stamp_utc})
        moves = self._X("stock.move", "search", [("picking_id", "in", picking_ids)])
        self._X("stock.move", "write", moves, {"date": stamp_utc})
        lines = self._X("stock.move.line", "search", [("move_id", "in", moves)])
        if lines:
            self._X("stock.move.line", "write", lines, {"date": stamp_utc})

    def _post_moves(self, move_ids: list[int], vals: dict) -> None:
        """Set dates on draft invoices/bills, then post them."""
        drafts = [m["id"] for m in self._X("account.move", "read", move_ids, fields=["state"]) if m["state"] == "draft"]
        if drafts:
            self._X("account.move", "write", drafts, vals)
            self._X("account.move", "action_post", drafts)

    def _register_payments(self, move_ids: list[int], day: str) -> int:
        if not move_ids:
            return 0
        moves = self._X("account.move", "read", move_ids, fields=["state", "payment_state"])
        open_ids = [m["id"] for m in moves if m["state"] == "posted" and m["payment_state"] in ("not_paid", "partial")]
        if open_ids:
            ctx = {"active_model": "account.move", "active_ids": open_ids}
            wiz = self._X("account.payment.register", "create", {"payment_date": day, "group_payment": False}, context=ctx)
            self._X("account.payment.register", "action_create_payments", [wiz], context=ctx)
        return len(open_ids)

    # ------------------------------------------------------------------ steps

    def _price_changes(self, day: str) -> None:
        changes = self.prices_by_date.get(day)
        if changes is None:
            return
        for price, group in changes.groupby("list_price"):
            ids = [self.templates[self._key(k)] for k in group["product_key"]]
            self._X("product.template", "write", ids, {"list_price": float(price)})
        self.stats["price_changes"] += len(changes)

    def _receipts(self, day: str) -> None:
        keys = self.po_by_receipt.get(day)
        if not keys:
            return
        pos = self.c.search_read("purchase.order", [("partner_ref", "in", keys)], ["partner_ref", "picking_ids"])
        if len(pos) != len(keys):
            raise LoadError(f"{day}: expected {len(keys)} purchase orders to receive, found {len(pos)} in Odoo.")
        po_ids = [po["id"] for po in pos]
        picking_ids = [p for po in pos for p in po["picking_ids"]]
        pending = self._X("stock.picking", "search", [("id", "in", picking_ids), ("state", "not in", ["done", "cancel"])])
        self._validate_pickings(pending, f"receipts of {day}")
        self._fix_picking_dates(picking_ids, to_utc(f"{day} {RECEIPT_TIME}"))

        # invoice_status only becomes 'to invoice' once the goods are received,
        # so it must be read AFTER validating the receipts.
        to_bill = self._X("purchase.order", "search", [("id", "in", po_ids), ("invoice_status", "=", "to invoice")])
        if to_bill:
            self._X("purchase.order", "action_create_invoice", to_bill)
        bills = sorted({i for po in self._X("purchase.order", "read", po_ids, fields=["invoice_ids"])
                        for i in po["invoice_ids"]})  # fmt: skip
        if not bills:
            raise LoadError(f"{day}: {len(pos)} purchase orders received but no vendor bill was created.")
        due = self.po_due[keys[0]]  # same receipt date -> same due date
        self._post_moves(bills, {"invoice_date": day, "date": day, "invoice_date_due": due})
        self.stats["receipts"] += len(pos)
        self.stats["vendor_bills"] += len(bills)

    def _sales(self, day: str) -> None:
        orders = self.so_by_date.get(day)
        if orders is None:
            return
        keys = list(orders["order_key"])
        found = {r["client_order_ref"]: r["id"]
                 for r in self.c.search_read("sale.order", [("client_order_ref", "in", keys)], ["client_order_ref"])}  # fmt: skip
        new_vals = []
        for o in orders.itertuples():
            if o.order_key in found:
                continue
            lines = self.so_lines[o.order_key]
            new_vals.append({
                "client_order_ref": o.order_key,
                "partner_id": self.customers[self._key(o.customer_key)],
                "user_id": self.users[self._key(o.salesperson_key)],
                "team_id": self.teams[self._key(o.team_key)],
                "warehouse_id": self.warehouses[self._key(o.warehouse_key)],
                "payment_term_id": self.terms[self._key(o.payment_term_key)],
                "date_order": to_utc(o.order_datetime),
                "order_line": [(0, 0, {
                    "product_id": self.products[self._key(ln.product_key)],
                    "product_uom_qty": float(ln.qty),
                    "price_unit": float(ln.price_unit),
                    "discount": float(ln.discount),
                }) for ln in lines.itertuples()],
            })  # fmt: skip
        if new_vals:
            ids = self._X("sale.order", "create", new_vals)
            found.update(zip([v["client_order_ref"] for v in new_vals], ids, strict=True))
            self.stats["sales_orders"] += len(ids)

        so_ids = [found[k] for k in keys]
        state = {r["id"]: r for r in self._X("sale.order", "read", so_ids, fields=["state", "date_order"])}
        drafts = [i for i in so_ids if state[i]["state"] in ("draft", "sent")]
        if drafts:
            self._X("sale.order", "action_confirm", drafts)
        # action_confirm stamps date_order with "now": restore the planned time.
        planned = dict(zip(orders["order_key"], orders["order_datetime"], strict=True))
        for key in keys:
            stamp = to_utc(planned[key])
            if found[key] in drafts or state[found[key]]["date_order"] != stamp:
                self._X("sale.order", "write", [found[key]], {"date_order": stamp})

        pickings = self._X("stock.picking", "search", [("sale_id", "in", so_ids)])
        pending = self._X("stock.picking", "search", [("id", "in", pickings), ("state", "not in", ["done", "cancel"])])
        self._validate_pickings(pending, f"deliveries of {day}")
        self._fix_picking_dates(pickings, to_utc(f"{day} {DELIVERY_TIME}"))

        to_invoice = self._X("sale.order", "search", [("id", "in", so_ids), ("invoice_status", "=", "to invoice")])
        if to_invoice:
            ctx = {"active_model": "sale.order", "active_ids": to_invoice}
            wiz = self._X("sale.advance.payment.inv", "create",
                          {"advance_payment_method": "delivered", "consolidated_billing": False}, context=ctx)  # fmt: skip
            self._X("sale.advance.payment.inv", "create_invoices", [wiz], context=ctx)
        invoices = sorted({i for r in self._X("sale.order", "read", so_ids, fields=["invoice_ids"]) for i in r["invoice_ids"]})
        self._post_moves(invoices, {"invoice_date": day})
        self.stats["invoices"] += len(invoices)

    def _payments(self, day: str) -> None:
        keys = self.so_pay_by_date.get(day)
        if keys:
            orders = self.c.search_read("sale.order", [("client_order_ref", "in", keys)], ["invoice_ids"])
            invoices = [i for o in orders for i in o["invoice_ids"]]
            if not invoices:
                raise LoadError(f"{day}: {len(keys)} sales orders due for payment have no invoice.")
            self.stats["customer_payments"] += self._register_payments(invoices, day)
        keys = self.po_pay_by_date.get(day)
        if keys:
            pos = self.c.search_read("purchase.order", [("partner_ref", "in", keys)], ["invoice_ids"])
            bills = sorted({i for p in pos for i in p["invoice_ids"]})
            if not bills:
                raise LoadError(f"{day}: {len(keys)} purchase orders due for payment have no vendor bill.")
            self.stats["vendor_payments"] += self._register_payments(bills, day)

    def _purchases(self, day: str) -> None:
        pos = self.po_by_date.get(day)
        if pos is None:
            return
        keys = list(pos["po_key"])
        found = {r["partner_ref"]: r["id"]
                 for r in self.c.search_read("purchase.order", [("partner_ref", "in", keys)], ["partner_ref"])}  # fmt: skip
        new_vals = []
        for p in pos.itertuples():
            if p.po_key in found:
                continue
            planned = to_utc(f"{p.receipt_date} {RECEIPT_TIME}")
            new_vals.append({
                "partner_ref": p.po_key,
                "partner_id": self.vendors[self._key(p.vendor_key)],
                "picking_type_id": self.incoming_type[self._key(p.warehouse_key)],
                "date_order": to_utc(f"{day} {PO_TIME}"),
                "date_planned": planned,
                "order_line": [(0, 0, {
                    "product_id": self.products[self._key(ln.product_key)],
                    "product_qty": float(ln.qty),
                    "price_unit": float(ln.price_unit),
                    "date_planned": planned,
                }) for ln in self.po_lines[p.po_key].itertuples()],
            })  # fmt: skip
        if new_vals:
            ids = self._X("purchase.order", "create", new_vals)
            found.update(zip([v["partner_ref"] for v in new_vals], ids, strict=True))
            self.stats["purchase_orders"] += len(ids)
        po_ids = [found[k] for k in keys]
        drafts = [r["id"] for r in self._X("purchase.order", "read", po_ids, fields=["state"]) if r["state"] in ("draft", "sent")]
        if drafts:
            self._X("purchase.order", "button_confirm", drafts)
            self._X("purchase.order", "write", drafts, {"date_approve": to_utc(f"{day} {PO_TIME}")})

    # ------------------------------------------------------------------ main

    def loaded_until(self) -> date | None:
        rows = self.c.search_read("ir.config_parameter", [("key", "=", LOADED_UNTIL_PARAM)], ["value"])
        return date.fromisoformat(rows[0]["value"]) if rows else None

    def load_day(self, d: date) -> None:
        day = d.isoformat()
        self._price_changes(day)
        self._receipts(day)
        self._sales(day)
        self._payments(day)
        self._purchases(day)

    def load(self, until: date) -> None:
        last = self.loaded_until()
        start = last + timedelta(days=1) if last else self.cfg.history_start
        horizon = self.cfg.sim.horizon
        if until > horizon:
            raise ValueError(f"--until {until} is beyond the plan horizon {horizon}.")
        days = working_days(start, until)
        if not days:
            log.info("Nothing to load: already loaded until %s.", last)
            return
        log.info("Loading %d working days: %s -> %s", len(days), days[0], days[-1])
        t0 = time.perf_counter()
        for n, d in enumerate(days, start=1):
            self.load_day(d)
            self._X("ir.config_parameter", "set_param", LOADED_UNTIL_PARAM, d.isoformat())
            if n % 10 == 0 or n == len(days):
                elapsed = time.perf_counter() - t0
                eta = elapsed / n * (len(days) - n)
                log.info("  %s  day %d/%d  %s  elapsed %.0fs, ETA %.0f min", d, n, len(days),
                         ", ".join(f"{k} {v}" for k, v in sorted(self.stats.items())), elapsed, eta / 60)  # fmt: skip
        # Non-working days at the end still count as loaded (nothing happens on them).
        self._X("ir.config_parameter", "set_param", LOADED_UNTIL_PARAM, until.isoformat())
