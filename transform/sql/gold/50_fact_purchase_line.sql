-- fact_purchase_line: one row per line of a confirmed purchase order.
-- Warehouse and receipt date come from the done receipt moves of the line.
CREATE OR REPLACE TABLE gold.fact_purchase_line AS
WITH received AS (
    SELECT sm.purchase_line_id,
           min(ld.warehouse_id)       AS warehouse_id,
           min(local_date(sm.date))   AS first_receipt_date
    FROM silver.stock_move sm
    JOIN silver.stock_location ld ON ld.id = sm.location_dest_id
    WHERE sm.purchase_line_id IS NOT NULL AND sm.state = 'done'
    GROUP BY 1
)
SELECT
    pl.id                         AS purchase_line_id,
    pl.order_id                   AS purchase_order_id,
    po.name                       AS purchase_order_number,
    po.partner_id                 AS vendor_id,
    local_date(po.date_order)     AS order_date,
    local_date(po.date_approve)   AS confirm_date,
    local_date(pl.date_planned)   AS planned_date,
    r.first_receipt_date          AS receipt_date,
    r.warehouse_id,
    pl.product_id,
    pl.product_qty                AS qty_ordered,
    pl.qty_received,
    pl.qty_invoiced,
    pl.price_unit,
    pl.discount / 100.0           AS discount_pct,
    pl.price_subtotal             AS amount_untaxed,
    po.state
FROM silver.purchase_order_line pl
JOIN silver.purchase_order po ON po.id = pl.order_id
LEFT JOIN received r ON r.purchase_line_id = pl.id
WHERE pl.display_type IS NULL AND po.state IN ('purchase', 'done');
