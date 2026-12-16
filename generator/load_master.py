"""Load the planned master data into the LOCAL demo Odoo (writes!).

Order matters: company -> payment terms -> warehouses -> salespeople -> teams
-> categories -> vendors -> products -> customers (+ segment tags) -> opening stock.
Every step is idempotent (external IDs; opening stock guarded by a system parameter).
"""

from __future__ import annotations

import logging

import pandas as pd

from common.odoo_client import OdooClient
from generator.config import XMLID_MODULE, ScenarioConfig
from generator.update_master import load_segment_tags
from generator.xmlids import XmlIds

log = logging.getLogger(__name__)

OPENING_STOCK_PARAM = f"{XMLID_MODULE}.opening_stock_date"
COGS_ACCOUNT_CODE = "501.01.01"  # l10n_mx "Cost of sales"
TZ = "America/Monterrey"


def _xid(prefix: str, key: str) -> str:
    return f"{prefix}_{key}".lower().replace("-", "_")


def _lookup_states(client: OdooClient) -> tuple[int, dict[str, int]]:
    mx = client.search_read("res.country", [("code", "=", "MX")], ["id"])[0]["id"]
    states = client.search_read("res.country.state", [("country_id", "=", mx)], ["code"])
    return mx, {s["code"]: s["id"] for s in states}


def load_company(client: OdooClient, cfg: ScenarioConfig, mx: int, states: dict[str, int]) -> int:
    company_id = client.search_read("res.company", [], ["id"], limit=1, order="id")[0]["id"]
    p = cfg.company
    client.execute("res.company", "write", [company_id], {
        "name": p.name, "street": p.street, "city": p.city, "zip": p.zip,
        "state_id": states[p.state_code], "country_id": mx,
    })  # fmt: skip
    log.info("Company: %s", p.name)
    return company_id


def load_payment_terms(client: OdooClient, xml: XmlIds, df: pd.DataFrame) -> dict[str, int]:
    """Reuse Odoo's terms by name; create the missing ones (e.g. 60 Days)."""
    model = "account.payment.term"
    ids: dict[str, int] = {}
    for t in df.itertuples():
        name = _xid("term", t.payment_term_key)
        found = client.search_read(model, [("name", "=", t.name)], ["id"], limit=1)
        if found:
            ids[t.payment_term_key] = xml.adopt(model, name, found[0]["id"])
            continue
        line = {"value": "percent", "value_amount": 100, "delay_type": "days_after", "nb_days": int(t.days)}
        ids[t.payment_term_key] = xml.ensure(model, [(name, {"name": t.name, "line_ids": [(0, 0, line)]})])[name]
        log.info("Created payment term %s", t.name)
    return ids


def load_warehouses(client: OdooClient, xml: XmlIds, df: pd.DataFrame) -> dict[str, int]:
    """The first planned warehouse takes over Odoo's default one; others are created."""
    default_wh = client.search_read("stock.warehouse", [], ["id"], limit=1, order="id")[0]["id"]
    ids: dict[str, int] = {}
    for i, w in enumerate(df.itertuples()):
        name = _xid("wh", w.warehouse_key)
        vals = {"name": w.name, "code": w.code}
        if i == 0:
            ids[w.warehouse_key] = xml.adopt("stock.warehouse", name, default_wh)
            client.execute("stock.warehouse", "write", [default_wh], vals)
        else:
            ids[w.warehouse_key] = xml.ensure("stock.warehouse", [(name, vals)])[name]
    log.info("Warehouses: %s", ", ".join(df["name"]))
    return ids


def load_salespeople(client: OdooClient, xml: XmlIds, df: pd.DataFrame) -> dict[str, int]:
    group = client.search_read(
        "ir.model.data", [("module", "=", "sales_team"), ("name", "=", "group_sale_salesman")], ["res_id"]
    )[0]["res_id"]
    rows = [
        (_xid("user", s.salesperson_key), {"name": s.name, "login": s.login, "email": s.login, "tz": TZ,
                                           "lang": "es_MX", "group_ids": [(4, group)]})
        for s in df.itertuples()
    ]  # fmt: skip
    created = xml.ensure("res.users", rows)
    return {s.salesperson_key: created[_xid("user", s.salesperson_key)] for s in df.itertuples()}


def load_teams(
    client: OdooClient, xml: XmlIds, teams: pd.DataFrame, people: pd.DataFrame, user_ids: dict[str, int]
) -> dict[str, int]:
    """The first planned team takes over Odoo's default 'Sales' team."""
    default_team = client.search_read("crm.team", [], ["id"], limit=1, order="id")[0]["id"]
    ids: dict[str, int] = {}
    for i, t in enumerate(teams.itertuples()):
        members = people[people["team_key"] == t.team_key]
        leader = members[members["is_leader"].astype(str) == "True"]["salesperson_key"]
        vals = {
            "name": t.name,
            "user_id": user_ids[leader.iloc[0]] if len(leader) else False,
            "member_ids": [(6, 0, [user_ids[k] for k in members["salesperson_key"]])],
        }
        name = _xid("team", t.team_key)
        if i == 0:
            ids[t.team_key] = xml.adopt("crm.team", name, default_team)
        else:
            ids[t.team_key] = xml.ensure("crm.team", [(name, {"name": t.name})])[name]
        client.execute("crm.team", "write", [ids[t.team_key]], vals)
    log.info("Teams: %s", ", ".join(teams["name"]))
    return ids


def load_categories(client: OdooClient, xml: XmlIds, df: pd.DataFrame) -> dict[str, int]:
    cogs = client.search_read("account.account", [("code", "=", COGS_ACCOUNT_CODE)], ["id"], limit=1)
    if not cogs:
        log.warning("Account %s not found; categories keep the default expense account.", COGS_ACCOUNT_CODE)
    rows = []
    for c in df.itertuples():
        vals = {"name": c.name, "property_cost_method": "average", "property_valuation": "real_time"}
        if cogs:
            vals["property_account_expense_categ_id"] = cogs[0]["id"]
        rows.append((_xid("categ", c.category_code), vals))
    created = xml.ensure("product.category", rows)
    return {c.category_code: created[_xid("categ", c.category_code)] for c in df.itertuples()}


def load_vendors(
    client: OdooClient, xml: XmlIds, df: pd.DataFrame, mx: int, states: dict[str, int], term_30: int
) -> dict[str, int]:
    rows = [
        (_xid("vendor", v.vendor_key), {
            "name": v.name, "ref": v.ref, "is_company": True, "supplier_rank": 1, "city": v.city,
            "state_id": states[v.state_code], "country_id": mx, "lang": "es_MX",
            "property_supplier_payment_term_id": term_30,
        })
        for v in df.itertuples()
    ]  # fmt: skip
    created = xml.ensure("res.partner", rows)
    return {v.vendor_key: created[_xid("vendor", v.vendor_key)] for v in df.itertuples()}


def load_products(
    client: OdooClient, xml: XmlIds, df: pd.DataFrame, categ_ids: dict[str, int], vendor_ids: dict[str, int]
) -> dict[str, int]:
    """Create product templates; return product_key -> product.product id."""
    rows = [
        (_xid("product", p.product_key), {
            "name": p.name, "default_code": p.product_key, "type": "consu", "is_storable": True,
            "categ_id": categ_ids[p.category_code], "list_price": float(p.list_price),
            "standard_price": float(p.cost), "invoice_policy": "delivery", "purchase_method": "receive",
            "sale_ok": True, "purchase_ok": True,
            "seller_ids": [(0, 0, {"partner_id": vendor_ids[p.vendor_key], "price": float(p.cost),
                                   "delay": int(p.lead_days)})],
        })
        for p in df.itertuples()
    ]  # fmt: skip
    tmpl_ids = xml.ensure("product.template", rows, batch_size=100)
    variants = client.search_read(
        "product.product", [("product_tmpl_id", "in", list(tmpl_ids.values()))], ["id", "product_tmpl_id"]
    )
    by_tmpl = {v["product_tmpl_id"][0]: v["id"] for v in variants}
    return {p.product_key: by_tmpl[tmpl_ids[_xid("product", p.product_key)]] for p in df.itertuples()}


def load_customers(
    client: OdooClient,
    xml: XmlIds,
    df: pd.DataFrame,
    mx: int,
    states: dict[str, int],
    term_ids: dict[str, int],
    user_ids: dict[str, int],
) -> dict[str, int]:
    rows = [
        (_xid("customer", c.customer_key), {
            "name": c.name, "ref": c.customer_key, "is_company": True, "customer_rank": 1,
            "street": c.street, "city": c.city, "state_id": states[c.state_code], "country_id": mx,
            "lang": "es_MX", "property_payment_term_id": term_ids[c.payment_term_key],
            # res.partner.team_id needs the CRM module; the order's team follows the salesperson.
            "user_id": user_ids[c.salesperson_key],
        })
        for c in df.itertuples()
    ]  # fmt: skip
    created = xml.ensure("res.partner", rows)
    return {c.customer_key: created[_xid("customer", c.customer_key)] for c in df.itertuples()}


def backdate_cost_anchors(client: OdooClient, product_ids: list[int], stamp_utc: str) -> int:
    """Odoo 19 logs every manual cost change as a product.value record dated "now".
    A full AVCO recompute (triggered e.g. when a vendor bill is posted) starts from the
    latest such record and replays only the stock moves dated after it, so an anchor
    dated today would reset the average cost of a backdated history to the initial
    cost. Move the initial-cost anchors to just before the opening stock moves."""
    ids = client.execute("product.value", "search", [
        ("product_id", "in", product_ids), ("move_id", "=", False), ("date", ">", stamp_utc),
    ])  # fmt: skip
    if ids:
        client.execute("product.value", "write", ids, {"date": stamp_utc})
    log.info("Cost anchors (product.value) dated %s: %d moved.", stamp_utc, len(ids))
    return len(ids)


def load_opening_stock(
    client: OdooClient,
    cfg: ScenarioConfig,
    df: pd.DataFrame,
    product_ids: dict[str, int],
    warehouse_ids: dict[str, int],
) -> None:
    """One inventory adjustment per product/warehouse, dated the opening stock date."""
    done = client.search_read("ir.config_parameter", [("key", "=", OPENING_STOCK_PARAM)], ["value"])
    if done:
        log.info("Opening stock already loaded (%s); skipping.", done[0]["value"])
        return

    wh = client.execute("stock.warehouse", "read", list(warehouse_ids.values()), fields=["lot_stock_id"])
    stock_loc = {w["id"]: w["lot_stock_id"][0] for w in wh}
    day = cfg.opening_stock_date.isoformat()
    ctx = {"inventory_mode": True}
    vals = [
        {"product_id": product_ids[r.product_key], "location_id": stock_loc[warehouse_ids[r.warehouse_key]],
         "inventory_quantity": float(r.qty), "accounting_date": day}
        for r in df.itertuples()
    ]  # fmt: skip
    batch = 200
    for start in range(0, len(vals), batch):
        quant_ids = client.execute("stock.quant", "create", vals[start : start + batch], context=ctx)
        client.execute("stock.quant", "action_apply_inventory", quant_ids, context=ctx)
        log.info("  opening stock: applied %d/%d", min(start + batch, len(vals)), len(vals))

    # Inventory moves are stamped "now"; move them to the opening date.
    stamp = f"{day} 12:00:00"
    moves = client.execute("stock.move", "search", [
        ("is_inventory", "=", True), ("state", "=", "done"), ("product_id", "in", list(product_ids.values())),
    ])  # fmt: skip
    client.execute("stock.move", "write", moves, {"date": stamp})
    lines = client.execute("stock.move.line", "search", [("move_id", "in", moves)])
    client.execute("stock.move.line", "write", lines, {"date": stamp})
    backdate_cost_anchors(client, list(product_ids.values()), f"{day} 00:00:00")
    client.execute("ir.config_parameter", "set_param", OPENING_STOCK_PARAM, day)
    log.info("Opening stock loaded: %d product-warehouse rows dated %s.", len(vals), day)


def load_master(client: OdooClient, cfg: ScenarioConfig, frames: dict[str, pd.DataFrame]) -> dict[str, dict]:
    """Load every master table. Returns the plan-key -> Odoo-id maps."""
    xml = XmlIds(client)
    mx, states = _lookup_states(client)
    load_company(client, cfg, mx, states)
    terms = load_payment_terms(client, xml, frames["payment_terms"])
    warehouses = load_warehouses(client, xml, frames["warehouses"])
    users = load_salespeople(client, xml, frames["salespeople"])
    teams = load_teams(client, xml, frames["teams"], frames["salespeople"], users)
    categories = load_categories(client, xml, frames["categories"])
    vendors = load_vendors(client, xml, frames["vendors"], mx, states, terms["30d"])
    products = load_products(client, xml, frames["products"], categories, vendors)
    customers = load_customers(client, xml, frames["customers"], mx, states, terms, users)
    load_segment_tags(client, xml, frames["customers"])
    load_opening_stock(client, cfg, frames["opening_stock"], products, warehouses)
    return {"terms": terms, "warehouses": warehouses, "users": users, "teams": teams,
            "categories": categories, "vendors": vendors, "products": products, "customers": customers}  # fmt: skip
