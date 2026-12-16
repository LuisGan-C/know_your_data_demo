-- fact_inventory_snapshot: stock per product x warehouse at every month end, plus
-- the data date (is_current). Rebuilt from done stock moves, so any past month can
-- be shown, not only today's stock.
--
-- Quantity: + moves into an internal location of the warehouse, - moves out of one.
-- Value: Odoo 19 stores each move's value (stock.move.value). With AVCO the unit
-- cost is company-wide, so unit cost = (value in - value out) / (qty in - qty out)
-- over all warehouses, and each warehouse's value = its qty x that unit cost.
-- PORTABILITY: Odoo <= 18 keeps values in stock.valuation.layer instead (Phase 4 limitation).
-- Age = days since the last move (in or out) of that product in that warehouse.
CREATE OR REPLACE TABLE gold.fact_inventory_snapshot AS
WITH mv AS (
    SELECT
        sm.product_id,
        local_date(sm.date)  AS d,
        sm.quantity          AS qty,
        coalesce(sm.value, 0) AS value,
        ls.usage = 'internal' AS from_stock,
        ld.usage = 'internal' AS to_stock,
        ls.warehouse_id      AS from_wh,
        ld.warehouse_id      AS to_wh
    FROM silver.stock_move sm
    JOIN silver.stock_location ls ON ls.id = sm.location_id
    JOIN silver.stock_location ld ON ld.id = sm.location_dest_id
    WHERE sm.state = 'done' AND (ls.usage = 'internal' OR ld.usage = 'internal')
),
wh_delta AS (   -- quantity change per product, warehouse and day
    SELECT product_id, warehouse_id, d, sum(dq) AS dq
    FROM (
        SELECT product_id, to_wh AS warehouse_id, d, qty AS dq FROM mv WHERE to_stock
        UNION ALL
        SELECT product_id, from_wh, d, -qty FROM mv WHERE from_stock
    )
    GROUP BY ALL
),
co_delta AS (   -- company-wide quantity and value change per product and day
    SELECT product_id, d,
           sum(CASE WHEN to_stock AND NOT from_stock THEN qty WHEN from_stock AND NOT to_stock THEN -qty ELSE 0 END) AS dq,
           sum(CASE WHEN to_stock AND NOT from_stock THEN value WHEN from_stock AND NOT to_stock THEN -value ELSE 0 END) AS dv
    FROM mv
    GROUP BY ALL
),
snap AS (       -- month ends before the data date, and the data date itself
    SELECT DISTINCT dd.month_end AS snapshot_date
    FROM gold.dim_date dd, gold.meta_freshness f
    WHERE dd.month_end < f.data_as_of AND dd.month_end >= (SELECT min(d) FROM mv)
    UNION
    SELECT data_as_of FROM gold.meta_freshness
),
wh_state AS (
    SELECT s.snapshot_date, w.product_id, w.warehouse_id, sum(w.dq) AS qty, max(w.d) AS last_move_date
    FROM snap s JOIN wh_delta w ON w.d <= s.snapshot_date
    GROUP BY ALL
),
co_state AS (
    SELECT s.snapshot_date, c.product_id, sum(c.dq) AS qty, sum(c.dv) AS value
    FROM snap s JOIN co_delta c ON c.d <= s.snapshot_date
    GROUP BY ALL
)
SELECT
    w.snapshot_date,
    w.snapshot_date = f.data_as_of                         AS is_current,
    w.product_id,
    w.warehouse_id,
    w.qty,
    CASE WHEN c.qty > 0 THEN c.value / c.qty END            AS unit_cost,
    w.qty * CASE WHEN c.qty > 0 THEN c.value / c.qty ELSE 0 END AS value,
    w.last_move_date,
    date_diff('day', w.last_move_date, w.snapshot_date)    AS days_since_last_move,
    CASE
        WHEN date_diff('day', w.last_move_date, w.snapshot_date) <= 30 THEN '0-30'
        WHEN date_diff('day', w.last_move_date, w.snapshot_date) <= 90 THEN '31-90'
        WHEN date_diff('day', w.last_move_date, w.snapshot_date) <= 180 THEN '91-180'
        ELSE '180+'
    END                                                    AS aging_bucket
FROM wh_state w
JOIN co_state c ON c.snapshot_date = w.snapshot_date AND c.product_id = w.product_id
CROSS JOIN gold.meta_freshness f
WHERE abs(w.qty) > 1e-9;
