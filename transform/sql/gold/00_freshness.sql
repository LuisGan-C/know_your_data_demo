-- Data as of: the last day with business activity (posted customer invoice or
-- confirmed sales order). Every period ("this month", "last 90 days") and every
-- "as of today" figure (AR aging, current stock) is resolved against this date,
-- not the wall clock, so a published file stays internally consistent.
CREATE SCHEMA IF NOT EXISTS gold;

CREATE OR REPLACE TABLE gold.meta_freshness AS
WITH activity AS (
    SELECT invoice_date AS d
    FROM silver.account_move
    WHERE state = 'posted' AND move_type IN ('out_invoice', 'out_refund')
    UNION ALL
    SELECT local_date(date_order)
    FROM silver.sale_order
    WHERE state IN ('sale', 'done')
)
SELECT
    max(d)                                   AS data_as_of,
    min(d)                                   AS history_start,
    CAST('${built_at}' AS TIMESTAMP)         AS built_at_utc,
    '${extract_run_id}'                      AS extract_run_id,
    '${odoo_version}'                        AS odoo_version,
    '${timezone}'                            AS timezone
FROM activity;
