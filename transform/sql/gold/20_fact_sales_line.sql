-- fact_sales_line: one row per product line of a POSTED customer invoice or credit note.
-- Revenue is recognized at invoice (it reconciles with Odoo's invoicing report and the GL).
-- Credit notes carry negative quantity, revenue and cost.
--
-- Cost (decision D-13, docs/adr/D-13-cost-of-sales.md): invoiced quantity x the sales line's unit cost (`purchase_price`,
-- module sale_margin: the AVCO cost when the order was confirmed). Falls back to the
-- product's current cost when the line has no sales order or the module is missing.
-- DQ check: total cost = the COGS journal lines on the invoices.
CREATE OR REPLACE TABLE gold.fact_sales_line AS
WITH lines AS (
    SELECT
        l.id                          AS invoice_line_id,
        l.move_id                     AS invoice_id,
        m.name                        AS invoice_number,
        m.move_type,
        m.invoice_date,
        m.commercial_partner_id       AS customer_id,
        m.invoice_user_id             AS salesperson_id,
        m.team_id,
        l.product_id,
        l.sale_line_ids[1]            AS sale_line_id,
        CASE m.move_type WHEN 'out_refund' THEN -1 ELSE 1 END AS sign,
        l.quantity,
        l.price_unit,
        l.discount,
        -l.balance                    AS revenue  -- company currency, before IVA, signed
    FROM silver.account_move_line l
    JOIN silver.account_move m ON m.id = l.move_id
    WHERE m.state = 'posted'
      AND m.move_type IN ('out_invoice', 'out_refund')
      AND l.display_type = 'product'
),
costed AS (
    SELECT
        lines.*,
        sol.order_id                                        AS sale_order_id,
        so.warehouse_id,
        lines.sign * lines.quantity                         AS qty,
        lines.sign * lines.quantity * lines.price_unit      AS gross_amount,
        lines.sign * lines.quantity * coalesce(sol.purchase_price, pp.standard_price) AS cost,
        CASE WHEN sol.purchase_price IS NOT NULL THEN 'sale_line' ELSE 'product_cost' END AS cost_source
    FROM lines
    LEFT JOIN silver.sale_order_line sol ON sol.id = lines.sale_line_id
    LEFT JOIN silver.sale_order so ON so.id = sol.order_id
    LEFT JOIN silver.product_product pp ON pp.id = lines.product_id
)
SELECT
    invoice_line_id, invoice_id, invoice_number, move_type, invoice_date,
    customer_id, salesperson_id, team_id, product_id, warehouse_id,
    sale_order_id, sale_line_id,
    qty,
    price_unit,                          -- unit price before discount
    discount / 100.0                    AS discount_pct,
    gross_amount,                        -- qty x unit price, before discount
    gross_amount - revenue              AS discount_amount,
    revenue,
    cost,
    revenue - cost                      AS gross_margin,
    revenue - cost < 0                  AS is_negative_margin,
    cost_source
FROM costed;
