"""Reconcile the master data in Odoo against the plan (read-only)."""

from __future__ import annotations

import logging
from collections import defaultdict

import pandas as pd

from check_odoo import Check
from common.odoo_client import OdooClient
from generator.config import XMLID_MODULE, ScenarioConfig
from generator.load_master import COGS_ACCOUNT_CODE

log = logging.getLogger(__name__)


def _xmlid_count(client: OdooClient, model: str, prefix: str) -> int:
    return client.execute(
        "ir.model.data", "search_count",
        [("module", "=", XMLID_MODULE), ("model", "=", model), ("name", "=like", f"{prefix}%")],
    )  # fmt: skip


def _records_by_xmlid(client: OdooClient, model: str, prefix: str, fields: list[str]) -> dict[str, dict]:
    """Records by xml-id suffix, read in the demo language (what users and the pipeline see)."""
    from generator.update_master import lang_context

    refs = client.search_read("ir.model.data", [("module", "=", XMLID_MODULE), ("model", "=", model),
                                                ("name", "=like", f"{prefix}%")], ["name", "res_id"])  # fmt: skip
    rows = client.execute(model, "read", [r["res_id"] for r in refs], fields=fields, context=lang_context())
    by_id = {r["id"]: r for r in rows}
    return {r["name"][len(prefix):]: by_id[r["res_id"]] for r in refs}


def _check_names(client: OdooClient, frames: dict[str, pd.DataFrame]) -> Check:
    """Names and cities in Odoo equal the plan files (catches encoding damage like 'AlmacÃ©n')."""
    pairs = [
        ("stock.warehouse", "wh_", frames["warehouses"], "warehouse_key", ["name"]),
        ("crm.team", "team_", frames["teams"], "team_key", ["name"]),
        ("res.users", "user_", frames["salespeople"], "salesperson_key", ["name"]),
        ("res.partner", "customer_", frames["customers"], "customer_key", ["name", "city"]),
        ("res.partner", "vendor_", frames["vendors"], "vendor_key", ["name", "city"]),
    ]
    bad = []
    for model, prefix, df, key, fields in pairs:
        recs = _records_by_xmlid(client, model, prefix, fields)
        for row in df.itertuples():
            rec = recs.get(str(getattr(row, key)).lower().replace("-", "_"))
            if rec and any(rec[f] != getattr(row, f) for f in fields):
                bad.append(f"{model} {getattr(row, key)}")
    return Check("Names and cities match the plan", "OK" if not bad else "FAIL",
                 f"{len(bad)} differ" + (f": {', '.join(bad[:4])}" if bad else ""))  # fmt: skip


def _check_segments(client: OdooClient, customers: pd.DataFrame) -> Check:
    """Each customer carries exactly its planned segment tag (Segmento / ...)."""
    from generator.update_master import SEGMENT_LABELS, SEGMENT_PARENT

    tags = client.search_read("res.partner.category", [("parent_id.name", "=", SEGMENT_PARENT)], ["name"])
    tag_name = {t["id"]: t["name"] for t in tags}
    recs = _records_by_xmlid(client, "res.partner", "customer_", ["category_id"])
    wrong = 0
    for c in customers.itertuples():
        rec = recs.get(c.customer_key.lower().replace("-", "_"))
        seg = [tag_name[t] for t in (rec["category_id"] if rec else []) if t in tag_name]
        wrong += seg != [SEGMENT_LABELS[c.segment]]
    return Check("Customer segment tags", "OK" if wrong == 0 else "FAIL", f"{len(customers) - wrong} / {len(customers)}")


def verify_master(client: OdooClient, cfg: ScenarioConfig, frames: dict[str, pd.DataFrame]) -> list[Check]:
    results: list[Check] = []

    def count(label: str, model: str, prefix: str, expected: int) -> None:
        got = _xmlid_count(client, model, prefix)
        results.append(Check(label, "OK" if got == expected else "FAIL", f"{got} / {expected}"))

    count("Warehouses", "stock.warehouse", "wh_", len(frames["warehouses"]))
    count("Salespeople", "res.users", "user_", len(frames["salespeople"]))
    count("Sales teams", "crm.team", "team_", len(frames["teams"]))
    count("Categories", "product.category", "categ_", len(frames["categories"]))
    count("Vendors", "res.partner", "vendor_", len(frames["vendors"]))
    count("Products", "product.template", "product_", len(frames["products"]))
    count("Customers", "res.partner", "customer_", len(frames["customers"]))

    company = client.search_read("res.company", [], ["name"], limit=1, order="id")[0]["name"]
    results.append(Check("Company name", "OK" if company == cfg.company.name else "FAIL", company))
    results.append(_check_names(client, frames))
    results.append(_check_segments(client, frames["customers"]))

    # Category costing setup
    cats = client.search_read(
        "product.category", [("name", "in", list(frames["categories"]["name"]))],
        ["property_cost_method", "property_valuation", "property_account_expense_categ_id"],
    )  # fmt: skip
    bad = [c for c in cats if c["property_cost_method"] != "average" or c["property_valuation"] != "real_time"]
    results.append(Check("Categories AVCO + perpetual", "OK" if not bad else "FAIL", f"{len(cats) - len(bad)} / {len(cats)}"))
    account_ids = list({c["property_account_expense_categ_id"][0] for c in cats if c["property_account_expense_categ_id"]})
    codes = {a["code"] for a in client.execute("account.account", "read", account_ids, fields=["code"])}
    results.append(Check("Categories COGS account", "OK" if codes == {COGS_ACCOUNT_CODE} else "WARN", ", ".join(sorted(codes))))

    # Team membership
    teams = client.search_read("crm.team", [("name", "in", list(frames["teams"]["name"]))], ["name", "member_ids", "user_id"])
    detail = ", ".join(f"{t['name']} {len(t['member_ids'])}" for t in teams)
    expected = frames["salespeople"]["team_key"].value_counts().sort_index().tolist()
    results.append(Check("Team members", "OK" if sorted(len(t["member_ids"]) for t in teams) == sorted(expected) else "FAIL", detail))

    # Opening stock: quantity and value per warehouse vs plan (generator products only).
    # Read from the opening inventory moves, not stock.quant, so the check stays valid
    # after transactions have moved the stock.
    tmpl_ids = [r["res_id"] for r in client.search_read(
        "ir.model.data", [("module", "=", XMLID_MODULE), ("model", "=", "product.template")], ["res_id"])]
    ours = ("product_id.product_tmpl_id", "in", tmpl_ids)
    plan = frames["opening_stock"].assign(value=lambda d: d["qty"] * d["unit_cost"])
    plan_by_wh = plan.groupby("warehouse_key")[["qty", "value"]].sum()
    wh_rows = client.search_read("stock.warehouse", [], ["code", "lot_stock_id"])
    code_to_key = {w.code: w.warehouse_key for w in frames["warehouses"].itertuples()}
    for w in wh_rows:
        key = code_to_key.get(w["code"])
        if key is None:
            continue
        opening = client.search_read(
            "stock.move",
            [("is_inventory", "=", True), ("state", "=", "done"), ("location_dest_id", "child_of", w["lot_stock_id"][0]), ours],
            ["quantity", "value"],
        )
        qty, value = sum(m["quantity"] for m in opening), sum(m["value"] for m in opening)
        exp_qty, exp_val = plan_by_wh.loc[key, "qty"], plan_by_wh.loc[key, "value"]
        ok = abs(qty - exp_qty) < 0.5 and abs(value - exp_val) <= max(1.0, exp_val * 0.0001)
        results.append(Check(f"Opening stock {w['code']}", "OK" if ok else "FAIL",
                             f"qty {qty:,.0f} / {exp_qty:,.0f}, value {value:,.2f} / {exp_val:,.2f}"))  # fmt: skip

    # Opening stock moves dated on the opening date
    moves = client.search_read("stock.move", [("is_inventory", "=", True), ("state", "=", "done"), ours], ["date"])
    dates = defaultdict(int)
    for m in moves:
        dates[m["date"][:10]] += 1
    on_date = dates.get(cfg.opening_stock_date.isoformat(), 0)
    results.append(Check("Opening stock move dates", "OK" if on_date == len(plan) else "WARN",
                         ", ".join(f"{d}: {n}" for d, n in sorted(dates.items()))))  # fmt: skip

    # Manual cost anchors must not postdate the opening stock (see load_master.backdate_cost_anchors)
    late = client.execute("product.value", "search_count", [
        ("move_id", "=", False), ours, ("date", ">", f"{cfg.opening_stock_date.isoformat()} 12:00:00")])
    results.append(Check("Cost anchors before opening stock", "OK" if late == 0 else "FAIL",
                         f"{late} product.value records dated after the opening stock"))  # fmt: skip

    # Any journal entries produced by the opening stock (dated where?)
    entries = client.search_read("account.move", [("move_type", "=", "entry"), ("journal_id.code", "=", "STJ")], ["date", "amount_total"])
    results.append(Check("Valuation journal entries", "OK",
                         f"{len(entries)} entries" + (f", dates {sorted({e['date'] for e in entries})}" if entries else "")))  # fmt: skip
    return results
