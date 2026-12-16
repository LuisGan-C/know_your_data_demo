"""Source reconciliation and integrity: gold must agree with Odoo's own records.

These checks hold for any Odoo instance (demo or client): they compare gold with
the extracted source documents, never with the synthetic plan.
"""

from __future__ import annotations

import pytest

MONEY_TOLERANCE = 0.01  # MXN


def test_silver_has_every_odoo_record(rows) -> None:
    """Each silver table holds one row per id that Odoo reported at the last extraction."""
    bad = rows("SELECT model, silver_rows, odoo_ids FROM silver.meta_counts WHERE silver_rows <> odoo_ids")
    assert not bad, f"silver vs Odoo id counts differ: {bad}"


@pytest.mark.parametrize(("table", "key"), [
    ("fact_sales_line", "invoice_line_id"), ("fact_ar_invoice", "invoice_id"),
    ("fact_purchase_line", "purchase_line_id"), ("dim_customer", "customer_id"),
    ("dim_product", "product_id"), ("dim_salesperson", "salesperson_id"), ("dim_warehouse", "warehouse_id"),
    ("dim_vendor", "vendor_id"), ("dim_date", "date"),
])  # fmt: skip
def test_primary_keys_unique_and_not_null(scalar, table: str, key: str) -> None:
    dupes = scalar(f"SELECT count(*) - count(DISTINCT {key}) FROM gold.{table}")
    nulls = scalar(f"SELECT count(*) FROM gold.{table} WHERE {key} IS NULL")
    assert (dupes, nulls) == (0, 0)


def test_inventory_snapshot_grain_unique(scalar) -> None:
    assert scalar("""SELECT count(*) FROM (SELECT snapshot_date, product_id, warehouse_id FROM gold.fact_inventory_snapshot
                     GROUP BY ALL HAVING count(*) > 1)""") == 0


@pytest.mark.parametrize(("fact", "column", "dim", "dim_key"), [
    ("fact_sales_line", "customer_id", "dim_customer", "customer_id"),
    ("fact_sales_line", "product_id", "dim_product", "product_id"),
    ("fact_sales_line", "salesperson_id", "dim_salesperson", "salesperson_id"),
    ("fact_sales_line", "warehouse_id", "dim_warehouse", "warehouse_id"),
    ("fact_sales_line", "invoice_date", "dim_date", "date"),
    ("fact_ar_invoice", "customer_id", "dim_customer", "customer_id"),
    ("fact_inventory_snapshot", "product_id", "dim_product", "product_id"),
    ("fact_inventory_snapshot", "warehouse_id", "dim_warehouse", "warehouse_id"),
    ("fact_purchase_line", "vendor_id", "dim_vendor", "vendor_id"),
    ("fact_purchase_line", "product_id", "dim_product", "product_id"),
    ("targets_monthly", "salesperson_id", "dim_salesperson", "salesperson_id"),
])  # fmt: skip
def test_foreign_keys_resolve(scalar, fact: str, column: str, dim: str, dim_key: str) -> None:
    orphans = scalar(f"""SELECT count(*) FROM gold.{fact} f
                         WHERE f.{column} IS NOT NULL AND f.{column} NOT IN (SELECT {dim_key} FROM gold.{dim})""")
    assert orphans == 0


def test_sales_lines_have_required_keys(scalar) -> None:
    missing = scalar("""SELECT count(*) FROM gold.fact_sales_line
                        WHERE invoice_date IS NULL OR customer_id IS NULL OR product_id IS NULL""")
    # A line without a sales order has no warehouse; anything else must have one.
    no_wh = scalar("SELECT count(*) FROM gold.fact_sales_line WHERE warehouse_id IS NULL AND sale_line_id IS NOT NULL")
    assert (missing, no_wh) == (0, 0)


def test_targets_match_a_salesperson(rows) -> None:
    unmatched = rows("SELECT DISTINCT salesperson_login FROM gold.targets_monthly WHERE salesperson_id IS NULL")
    assert not unmatched, f"target logins not found in Odoo: {unmatched}"


def test_revenue_by_month_equals_posted_invoices(rows) -> None:
    """Monthly revenue (invoice lines) = Odoo's invoice untaxed totals, to the centavo."""
    diff = rows(f"""
        WITH docs AS (
            SELECT strftime(invoice_date, '%Y-%m') AS ym, sum(amount_untaxed_signed) AS odoo
            FROM silver.account_move
            WHERE state = 'posted' AND move_type IN ('out_invoice', 'out_refund') GROUP BY 1),
        gold AS (SELECT strftime(invoice_date, '%Y-%m') AS ym, sum(revenue) AS gold FROM gold.fact_sales_line GROUP BY 1)
        SELECT coalesce(d.ym, g.ym), round(odoo, 2), round(gold, 2)
        FROM docs d FULL JOIN gold g ON g.ym = d.ym
        WHERE abs(coalesce(odoo, 0) - coalesce(gold, 0)) > {MONEY_TOLERANCE}""")
    assert not diff, f"months that differ (month, Odoo, gold): {diff}"


def test_cost_of_sales_equals_gl_cogs(scalar) -> None:
    """Line cost (sale_margin unit cost) = the COGS journal lines Odoo posted on the invoices.

    The expense side of the COGS pairs is the account whose COGS balance is positive.
    Odoo rounds each COGS line to the centavo, gold keeps the exact product, so allow 1 MXN.
    """
    gl = scalar("""
        WITH cogs AS (
            SELECT l.account_id, sum(l.balance) AS balance
            FROM silver.account_move_line l JOIN silver.account_move m ON m.id = l.move_id
            WHERE m.state = 'posted' AND m.move_type IN ('out_invoice', 'out_refund') AND l.display_type = 'cogs'
            GROUP BY 1)
        SELECT sum(balance) FROM cogs WHERE balance > 0""")
    gold = scalar("SELECT sum(cost) FROM gold.fact_sales_line")
    assert gl is not None, "no COGS lines found (Odoo version or valuation setup without anglo-saxon COGS?)"
    assert abs(gold - gl) <= 1.0, f"gold cost {gold:,.2f} vs GL COGS {gl:,.2f}"


def test_receivables_equal_open_receivable_lines(scalar) -> None:
    gold = scalar("SELECT sum(amount_residual) FROM gold.fact_ar_invoice")
    odoo = scalar("""SELECT sum(l.amount_residual) FROM silver.account_move_line l
                     JOIN silver.account_move m ON m.id = l.move_id
                     WHERE m.state = 'posted' AND m.move_type IN ('out_invoice', 'out_refund')
                       AND l.display_type = 'payment_term'""")
    assert abs(gold - odoo) <= MONEY_TOLERANCE, f"gold AR {gold:,.2f} vs receivable lines {odoo:,.2f}"


def test_paid_invoices_have_a_paid_date(scalar) -> None:
    assert scalar("SELECT count(*) FROM gold.fact_ar_invoice WHERE amount_residual = 0 AND paid_date IS NULL") == 0


def test_current_stock_equals_odoo_quants(rows) -> None:
    """Stock rebuilt from moves (today's snapshot) = Odoo's on-hand quantities per product and warehouse."""
    diff = rows("""
        WITH odoo AS (
            SELECT product_id, warehouse_id, sum(quantity) AS qty FROM silver.stock_quant GROUP BY ALL HAVING sum(quantity) <> 0),
        gold AS (SELECT product_id, warehouse_id, qty FROM gold.fact_inventory_snapshot WHERE is_current)
        SELECT coalesce(o.product_id, g.product_id), coalesce(o.warehouse_id, g.warehouse_id), o.qty, g.qty
        FROM odoo o FULL JOIN gold g ON g.product_id = o.product_id AND g.warehouse_id = o.warehouse_id
        WHERE abs(coalesce(o.qty, 0) - coalesce(g.qty, 0)) > 1e-6
        LIMIT 10""")
    assert not diff, f"(product, warehouse, Odoo qty, gold qty): {diff}"


def test_current_stock_value_equals_odoo_average_cost(scalar) -> None:
    """Today's value = on-hand qty x Odoo's current average cost (standard_price), within rounding."""
    gold = scalar("SELECT sum(value) FROM gold.fact_inventory_snapshot WHERE is_current")
    odoo = scalar("""SELECT sum(i.qty * p.current_unit_cost) FROM gold.fact_inventory_snapshot i
                     JOIN gold.dim_product p USING (product_id) WHERE i.is_current""")
    assert abs(gold / odoo - 1) <= 1e-4, f"gold {gold:,.2f} vs qty x Odoo cost {odoo:,.2f}"


def test_margins_are_plausible(scalar) -> None:
    """No invoice line with a margin outside -100%..95% (catches unit or sign errors in cost)."""
    bad = scalar("""SELECT count(*) FROM gold.fact_sales_line
                    WHERE revenue <> 0 AND (gross_margin / revenue < -1 OR gross_margin / revenue > 0.95)""")
    assert bad == 0


def test_freshness_is_set(rows) -> None:
    [(as_of, start)] = rows("SELECT data_as_of, history_start FROM gold.meta_freshness")
    assert as_of is not None and start is not None and start <= as_of
