-- targets_monthly: sales targets kept outside Odoo (a spreadsheet the client provides).
-- Input columns: month (YYYY-MM), salesperson_login (the Odoo login), target_amount
-- (MXN before IVA). Other columns are ignored. Unmatched logins fail a DQ check.
CREATE OR REPLACE TABLE gold.targets_monthly AS
SELECT
    CAST(strptime(t.month || '-01', '%Y-%m-%d') AS DATE) AS month_start,
    t.salesperson_login,
    s.salesperson_id,
    s.team_id,
    CAST(t.target_amount AS DOUBLE)                      AS target_amount
FROM ${targets_source} t
LEFT JOIN gold.dim_salesperson s ON lower(s.login) = lower(t.salesperson_login);
