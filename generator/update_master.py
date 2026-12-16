"""Bring existing master records in the demo Odoo in line with the plan files (writes!).

`load-master` only creates what is missing, so later corrections to the plan's
text (names, cities) or new attributes would never reach an already-loaded
database. This step updates them in place, writing only values that differ, so
the extraction's incremental run sees exactly what changed.

Also loads the customer segment as partner tags: a parent tag "Segmento" with
children "Cuenta clave", "Regular" and "Ocasional". That is how a real Odoo user
would segment customers, so analytics reads it from Odoo like any client data.
"""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from common.odoo_client import OdooClient
from common.settings import get_env
from generator.config import ScenarioConfig
from generator.xmlids import XmlIds

log = logging.getLogger(__name__)

SEGMENT_PARENT = "Segmento"
SEGMENT_LABELS = {"key": "Cuenta clave", "regular": "Regular", "occasional": "Ocasional"}


def _xid(prefix: str, key: str) -> str:
    return f"{prefix}_{key}".lower().replace("-", "_")


def lang_context() -> dict[str, str]:
    """Read and write in the demo's language. Translatable names (e.g. crm.team.name) keep a
    value per language: a write without a language only changes the English one, so a record
    adopted from Odoo's defaults (the "Sales" team) would still read "Ventas" in Spanish."""
    return {"lang": get_env("ODOO_LANG", "es_MX")}


def _sync(client: OdooClient, xml: XmlIds, model: str, wanted: dict[str, dict[str, Any]]) -> int:
    """Write `wanted` values (xml-id name -> vals) where Odoo differs. Returns records written."""
    ids = xml.existing(model)
    missing = sorted(set(wanted) - set(ids))
    if missing:
        raise RuntimeError(f"{model}: records not loaded yet ({', '.join(missing[:5])}...); run load-master first.")
    fields = sorted({f for vals in wanted.values() for f in vals})
    ctx = lang_context()
    current = {r["id"]: r for r in client.execute(model, "read", [ids[n] for n in wanted], fields=fields, context=ctx)}
    written = 0
    for name, vals in wanted.items():
        rec = current[ids[name]]
        diff = {f: v for f, v in vals.items() if rec[f] != v}  # plain text fields only
        if diff:
            client.execute(model, "write", [ids[name]], diff, context=ctx)
            written += 1
    log.info("  %s: %d of %d records updated", model, written, len(wanted))
    return written


def sync_master_text(client: OdooClient, xml: XmlIds, cfg: ScenarioConfig, frames: dict[str, pd.DataFrame]) -> int:
    """Names, streets and cities from the plan files -> Odoo."""
    company_id = client.search_read("res.company", [], ["id"], limit=1, order="id")[0]["id"]
    p = cfg.company
    company = client.execute("res.company", "read", [company_id], fields=["name", "street", "city"])[0]
    total = 0
    if (company["name"], company["street"], company["city"]) != (p.name, p.street, p.city):
        client.execute("res.company", "write", [company_id], {"name": p.name, "street": p.street, "city": p.city})
        log.info("  res.company: updated to %s", p.name)
        total += 1
    total += _sync(client, xml, "stock.warehouse",
                   {_xid("wh", w.warehouse_key): {"name": w.name} for w in frames["warehouses"].itertuples()})
    total += _sync(client, xml, "crm.team",
                   {_xid("team", t.team_key): {"name": t.name} for t in frames["teams"].itertuples()})
    total += _sync(client, xml, "res.users",
                   {_xid("user", s.salesperson_key): {"name": s.name} for s in frames["salespeople"].itertuples()})
    total += _sync(client, xml, "res.partner",
                   {_xid("vendor", v.vendor_key): {"name": v.name, "city": v.city}
                    for v in frames["vendors"].itertuples()})  # fmt: skip
    total += _sync(client, xml, "res.partner",
                   {_xid("customer", c.customer_key): {"name": c.name, "street": c.street, "city": c.city}
                    for c in frames["customers"].itertuples()})  # fmt: skip
    return total


def load_segment_tags(client: OdooClient, xml: XmlIds, customers: pd.DataFrame) -> int:
    """Tag each customer with exactly one segment tag (other tags are left alone)."""
    model = "res.partner.category"
    parent = xml.ensure(model, [("segment", {"name": SEGMENT_PARENT})])["segment"]
    children = xml.ensure(model, [(f"segment_{k}", {"name": label, "parent_id": parent})
                                  for k, label in SEGMENT_LABELS.items()])  # fmt: skip
    tag_of = {k: children[f"segment_{k}"] for k in SEGMENT_LABELS}
    all_tags = set(tag_of.values())
    partner_ids = xml.existing("res.partner")
    rows = client.execute("res.partner", "read", [partner_ids[_xid("customer", c.customer_key)]
                                                  for c in customers.itertuples()], fields=["category_id"])  # fmt: skip
    current = {r["id"]: set(r["category_id"]) for r in rows}
    written = 0
    for c in customers.itertuples():
        pid = partner_ids[_xid("customer", c.customer_key)]
        want = tag_of[c.segment]
        have = current[pid] & all_tags
        if have != {want}:
            ops = [(3, t) for t in have - {want}] + [(4, want)]
            client.execute("res.partner", "write", [pid], {"category_id": ops})
            written += 1
    log.info("  Segment tags: %d of %d customers updated (%s)", written, len(customers),
             ", ".join(f"{SEGMENT_LABELS[k]} {n}" for k, n in customers["segment"].value_counts().items()))  # fmt: skip
    return written


def update_master(client: OdooClient, cfg: ScenarioConfig, frames: dict[str, pd.DataFrame]) -> int:
    xml = XmlIds(client)
    log.info("Updating master data text from the plan files...")
    n = sync_master_text(client, xml, cfg, frames)
    log.info("Loading customer segment tags...")
    n += load_segment_tags(client, xml, frames["customers"])
    log.info("update-master: %d records written.", n)
    return n
