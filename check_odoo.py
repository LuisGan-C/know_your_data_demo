"""Verify that the Odoo instance is ready for the analytics demo.

Read-only: safe to run against any instance, including a client's.

Usage (from the project root):
    python check_odoo.py

Exit code 0 if no check FAILs (WARNs are allowed), 1 otherwise.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass

from common.logging_utils import setup_logging
from common.odoo_client import OdooClient
from common.settings import load_odoo_settings

log = logging.getLogger("check_odoo")

EXPECTED_MAJOR_VERSION = 19

REQUIRED_MODULES = [
    "sale_management",
    "sale_margin",
    "sale_stock",
    "account",
    "stock",
    "stock_account",
    "purchase",
    "purchase_stock",
]

# Models the extractors will read (see docs/odoo-bi-demo-context.md §4.3).
KEY_MODELS = [
    "sale.order", "sale.order.line", "crm.team", "res.users",
    "res.partner", "product.product", "product.template", "product.category",
    "account.move", "account.move.line", "account.payment", "account.payment.term",
    "stock.quant", "stock.move", "stock.move.line", "stock.warehouse", "stock.location",
    "purchase.order", "purchase.order.line",
]  # fmt: skip

# Fields the gold layer depends on. A missing one means the field mapping in
# config/ will need a version-specific override.
KEY_FIELDS = {
    "sale.order.line": ["order_id", "product_id", "product_uom_qty", "price_unit", "discount",
                        "price_subtotal", "purchase_price", "margin", "qty_invoiced"],
    "sale.order": ["date_order", "partner_id", "user_id", "team_id", "state", "amount_untaxed"],
    "account.move": ["move_type", "state", "invoice_date", "invoice_date_due", "amount_untaxed",
                     "amount_total", "amount_residual", "payment_state", "partner_id",
                     "invoice_user_id", "team_id"],
    "account.move.line": ["move_id", "product_id", "quantity", "price_subtotal", "balance", "display_type"],
    "stock.move": ["product_id", "product_uom_qty", "quantity", "date", "state",
                   "location_id", "location_dest_id"],
    "stock.quant": ["product_id", "location_id", "quantity"],
    "res.partner": ["customer_rank", "property_payment_term_id", "user_id", "write_date"],
}  # fmt: skip


@dataclass
class Check:
    name: str
    status: str  # OK | WARN | FAIL
    detail: str = ""


def run_checks(client: OdooClient) -> list[Check]:
    """Run all readiness checks and return their results."""
    results: list[Check] = []

    # 1. Server version
    info = client.server_version()
    major = info.get("server_version_info", [None])[0]
    results.append(
        Check(
            "Odoo version",
            "OK" if major == EXPECTED_MAJOR_VERSION else "WARN",
            f"{info.get('server_version')} ({info.get('server_serie')})",
        )
    )

    # 2. Modules
    modules = client.search_read(
        "ir.module.module", [("name", "in", REQUIRED_MODULES + ["l10n_mx"])], ["name", "state"]
    )
    state_by_name = {m["name"]: m["state"] for m in modules}
    for name in REQUIRED_MODULES:
        state = state_by_name.get(name, "not found")
        results.append(Check(f"Module {name}", "OK" if state == "installed" else "FAIL", state))
    mx_state = state_by_name.get("l10n_mx", "not found")
    results.append(Check("Module l10n_mx (MX chart of accounts)", "OK" if mx_state == "installed" else "WARN", mx_state))

    edi = client.search_read(
        "ir.module.module", [("name", "=like", "l10n_mx_edi%"), ("state", "=", "installed")], ["name"]
    )
    results.append(
        Check(
            "No Mexican EDI/CFDI modules",
            "OK" if not edi else "WARN",
            ", ".join(m["name"] for m in edi) or "none installed",
        )
    )

    # 3. Company: country, currency, default sales tax
    company_fields = ["name", "currency_id", "country_id"]
    has_sale_tax_field = "account_sale_tax_id" in client.field_names("res.company")
    if has_sale_tax_field:
        company_fields.append("account_sale_tax_id")
    company = client.search_read("res.company", [], company_fields, limit=1, order="id")[0]
    currency = company["currency_id"][1] if company["currency_id"] else None
    country = company["country_id"][1] if company["country_id"] else None
    results.append(Check("Company currency", "OK" if currency == "MXN" else "FAIL", f"{company['name']}: {currency}"))
    results.append(Check("Company country", "OK" if country in ("Mexico", "México") else "WARN", str(country)))

    if has_sale_tax_field and company.get("account_sale_tax_id"):
        tax = client.execute("account.tax", "read", [company["account_sale_tax_id"][0]], fields=["name", "amount"])[0]
        results.append(
            Check("Default sales tax", "OK" if tax["amount"] == 16 else "WARN", f"{tax['name']} ({tax['amount']}%)")
        )
    else:
        results.append(Check("Default sales tax", "WARN", "not configured or field not available"))

    # 4. Key models and fields
    for model in KEY_MODELS:
        if not client.model_exists(model):
            results.append(Check(f"Model {model}", "FAIL", "missing"))
    if all(c.status != "FAIL" for c in results if c.name.startswith("Model ")):
        results.append(Check("Key models", "OK", f"{len(KEY_MODELS)} models present"))

    for model, fields in KEY_FIELDS.items():
        missing = sorted(set(fields) - client.field_names(model))
        results.append(
            Check(
                f"Fields on {model}",
                "OK" if not missing else "WARN",
                "all present" if not missing else "missing: " + ", ".join(missing),
            )
        )

    # 5. Inventory valuation storage (drives the inventory extractor design)
    #    Odoo <= 18: stock.valuation.layer. Odoo 19: value fields on stock.move / stock.quant.
    if client.model_exists("stock.valuation.layer"):
        results.append(Check("Stock valuation storage", "OK", "stock.valuation.layer (Odoo <= 18 layout)"))
    elif {"value", "remaining_value"} <= client.field_names("stock.move") and "value" in client.field_names(
        "stock.quant"
    ):
        results.append(Check("Stock valuation storage", "OK", "stock.move.value / stock.quant.value (Odoo 19 layout)"))
    else:
        results.append(Check("Stock valuation storage", "WARN", "no known valuation layout found"))

    return results


def print_report(results: list[Check]) -> None:
    width = max(len(c.name) for c in results)
    print()
    for c in results:
        print(f"  [{c.status:<4}] {c.name:<{width}}  {c.detail}")
    counts = {s: sum(c.status == s for c in results) for s in ("OK", "WARN", "FAIL")}
    print(f"\n  {counts['OK']} OK, {counts['WARN']} WARN, {counts['FAIL']} FAIL\n")


def main() -> int:
    setup_logging()
    settings = load_odoo_settings()
    log.info("Checking %s (database '%s')", settings.url, settings.db)
    client = OdooClient.from_settings(settings, read_only=True)
    results = run_checks(client)
    print_report(results)
    return 1 if any(c.status == "FAIL" for c in results) else 0


if __name__ == "__main__":
    sys.exit(main())
