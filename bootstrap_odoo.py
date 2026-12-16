"""Create and configure the LOCAL demo Odoo database (Phase 1).

Idempotent: safe to re-run. Each step checks the current state first.

Steps:
  1. Wait for the Odoo server to respond.
  2. Create the database (no demo data, Spanish/Mexico) if it does not exist.
  3. Install Sales, Invoicing, Inventory, Purchase and sale_margin.
  4. Configure the company: MXN currency, admin timezone, discount and
     multi-location settings.
  5. Run the read-only readiness checks from check_odoo.py.

This script WRITES to Odoo. Only ever point it at the local demo instance.

Usage (from the project root):
    python bootstrap_odoo.py
"""

from __future__ import annotations

import logging
import sys

from check_odoo import print_report, run_checks
from common.logging_utils import setup_logging
from common.odoo_client import OdooClient, server_proxy, wait_for_server
from common.settings import OdooSettings, get_env, load_odoo_settings

log = logging.getLogger("bootstrap_odoo")

# Modules we explicitly request; their auto-install glue (sale_stock,
# stock_account, purchase_stock, l10n_mx) is pulled in by Odoo.
MODULES_TO_INSTALL = ["sale_management", "account", "stock", "purchase", "sale_margin"]

# res.config.settings flags to turn on, if they exist in this version.
SETTINGS_FLAGS = {
    "group_discount_per_so_line": "Discounts on sales order lines",
    "group_stock_multi_locations": "Storage locations / multiple warehouses",
}


def ensure_database(settings: OdooSettings, master_password: str, lang: str, country_code: str) -> bool:
    """Create the database if needed. Returns True if it was created."""
    db_service = server_proxy(f"{settings.url}/xmlrpc/2/db", timeout=900)
    if db_service.db_exist(settings.db):
        log.info("Database '%s' already exists; skipping creation.", settings.db)
        return False

    log.info("Creating database '%s' (lang=%s, country=%s, no demo data). This takes ~1 minute...",
             settings.db, lang, country_code)
    db_service.create_database(
        master_password, settings.db, False, lang, settings.password, settings.username, country_code
    )
    log.info("Database created.")
    return True


def install_modules(client: OdooClient, names: list[str]) -> None:
    """Install the given modules (and dependencies) in a single operation."""
    modules = client.search_read("ir.module.module", [("name", "in", names)], ["name", "state"])
    unknown = set(names) - {m["name"] for m in modules}
    if unknown:
        raise RuntimeError(f"Modules not found in this Odoo: {sorted(unknown)}")

    pending = [m for m in modules if m["state"] != "installed"]
    if not pending:
        log.info("All modules already installed.")
        return

    log.info("Installing %s. This can take several minutes...", ", ".join(m["name"] for m in pending))
    client.execute("ir.module.module", "button_immediate_install", [m["id"] for m in pending])
    log.info("Module installation finished.")


def configure_company(client: OdooClient, timezone: str) -> None:
    """Make sure the company uses MXN and set useful demo settings."""
    company = client.search_read("res.company", [], ["name", "currency_id"], limit=1, order="id")[0]
    if company["currency_id"][1] != "MXN":
        mxn = client.search_read(
            "res.currency", [("name", "=", "MXN"), ("active", "in", [True, False])], ["id"], limit=1
        )[0]
        client.execute("res.currency", "write", [mxn["id"]], {"active": True})
        client.execute("res.company", "write", [company["id"]], {"currency_id": mxn["id"]})
        log.info("Company currency set to MXN.")
    else:
        log.info("Company currency is already MXN.")

    client.execute("res.users", "write", [client.uid], {"tz": timezone})
    log.info("Admin user timezone set to %s.", timezone)

    available = client.field_names("res.config.settings")
    values = {}
    for field, label in SETTINGS_FLAGS.items():
        if field in available:
            values[field] = True
            log.info("Enabling setting: %s (%s)", label, field)
        else:
            log.warning("Setting %s not available in this version; skipped.", field)
    if values:
        wizard_id = client.execute("res.config.settings", "create", values)
        client.execute("res.config.settings", "execute", [wizard_id])


def main() -> int:
    setup_logging()
    settings = load_odoo_settings()
    master_password = get_env("ODOO_MASTER_PASSWORD", required=True)
    lang = get_env("ODOO_LANG", "es_MX")
    country_code = get_env("ODOO_COUNTRY_CODE", "mx")
    timezone = get_env("ODOO_TIMEZONE", "America/Monterrey")

    log.info("Waiting for Odoo at %s ...", settings.url)
    version = wait_for_server(settings.url)
    log.info("Odoo is up: %s", version.get("server_version"))

    ensure_database(settings, master_password, lang, country_code)

    writer = OdooClient.from_settings(settings, read_only=False, timeout=1800)
    install_modules(writer, MODULES_TO_INSTALL)
    configure_company(writer, timezone)

    log.info("Running readiness checks...")
    results = run_checks(OdooClient.from_settings(settings, read_only=True))
    print_report(results)

    failed = [c for c in results if c.status == "FAIL"]
    if failed:
        log.error("%d check(s) failed.", len(failed))
        return 1
    log.info("Done. Open %s/odoo and log in as '%s'.", settings.url, settings.username)
    return 0


if __name__ == "__main__":
    sys.exit(main())
