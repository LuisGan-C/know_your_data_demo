-- Dimensions. Names always come from here, never from the *_name columns that
-- bronze copied onto transactions (those are not refreshed when a record is renamed).

-- dim_date: from the first year with stock activity to two years after the data date.
CREATE OR REPLACE TABLE gold.dim_date AS
WITH bounds AS (
    SELECT
        date_trunc('year', least(f.history_start,
                                 (SELECT min(local_date(date)) FROM silver.stock_move WHERE state = 'done'))) AS first_day,
        CAST(date_trunc('year', f.data_as_of) + INTERVAL 2 YEAR - INTERVAL 1 DAY AS DATE) AS last_day
    FROM gold.meta_freshness f
),
days AS (
    SELECT CAST(t.d AS DATE) AS date
    FROM bounds, generate_series(CAST(first_day AS TIMESTAMP), CAST(last_day AS TIMESTAMP), INTERVAL 1 DAY) AS t(d)
)
SELECT
    date,
    year(date)                                         AS year,
    quarter(date)                                      AS quarter,
    month(date)                                        AS month,
    CAST(date_trunc('month', date) AS DATE)            AS month_start,
    last_day(date)                                     AS month_end,
    strftime(date, '%Y-%m')                            AS year_month,
    year(date) || '-T' || quarter(date)                AS year_quarter,
    ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
     'septiembre', 'octubre', 'noviembre', 'diciembre'][month(date)] AS month_name_es,
    ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
     'September', 'October', 'November', 'December'][month(date)]    AS month_name_en,
    isodow(date)                                       AS day_of_week,  -- 1 = Monday
    isodow(date) >= 6                                  AS is_weekend
FROM days;

CREATE OR REPLACE TABLE gold.dim_warehouse AS
SELECT id AS warehouse_id, code AS warehouse_code, name AS warehouse_name, active
FROM silver.stock_warehouse;

CREATE OR REPLACE TABLE gold.dim_team AS
SELECT id AS team_id, name AS team_name, user_id AS leader_id, active
FROM silver.crm_team;

-- Salespeople: users who sell (on orders or invoices) or belong to a sales team.
CREATE OR REPLACE TABLE gold.dim_salesperson AS
WITH sellers AS (
    SELECT invoice_user_id AS user_id FROM silver.account_move WHERE invoice_user_id IS NOT NULL
    UNION SELECT user_id FROM silver.sale_order WHERE user_id IS NOT NULL
    UNION SELECT id FROM silver.res_users WHERE sale_team_id IS NOT NULL
)
SELECT
    u.id            AS salesperson_id,
    p.name          AS salesperson_name,
    u.login,
    u.sale_team_id  AS team_id,
    t.name          AS team_name,
    u.active
FROM silver.res_users u
JOIN silver.res_partner p ON p.id = u.partner_id
LEFT JOIN silver.crm_team t ON t.id = u.sale_team_id
WHERE u.id IN (SELECT user_id FROM sellers);

CREATE OR REPLACE TABLE gold.dim_product AS
SELECT
    pp.id                     AS product_id,
    pp.default_code           AS product_code,
    pt.name                   AS product_name,
    pt.categ_id               AS category_id,
    c.name                    AS category_name,
    pt.type                   AS product_type,
    pt.list_price,
    pp.standard_price         AS current_unit_cost,  -- AVCO today
    pt.uom_id_name            AS uom,
    pt.sale_ok,
    pt.purchase_ok,
    pp.active AND pt.active   AS active
FROM silver.product_product pp
JOIN silver.product_template pt ON pt.id = pp.product_tmpl_id
LEFT JOIN silver.product_category c ON c.id = pt.categ_id;

-- Customers: the commercial partner of customer invoices, plus anyone flagged as customer.
-- Segment = the customer's tag under the parent tag '${segment_tag}' (e.g. "Segmento / Cuenta clave").
CREATE OR REPLACE TABLE gold.dim_customer AS
WITH tags AS (
    SELECT id AS partner_id, unnest(category_id) AS tag_id FROM silver.res_partner
),
segment AS (
    SELECT tags.partner_id, min(tag.name) AS segment
    FROM tags
    JOIN silver.res_partner_category tag ON tag.id = tags.tag_id
    JOIN silver.res_partner_category parent ON parent.id = tag.parent_id AND parent.name = '${segment_tag}'
    GROUP BY 1
),
invoiced AS (
    SELECT commercial_partner_id AS partner_id, min(invoice_date) AS first_invoice_date,
           max(invoice_date) AS last_invoice_date
    FROM silver.account_move
    WHERE state = 'posted' AND move_type IN ('out_invoice', 'out_refund')
    GROUP BY 1
)
SELECT
    p.id                              AS customer_id,
    p.name                            AS customer_name,
    p.ref                             AS customer_ref,
    p.vat,
    p.city,
    p.state_id_name                   AS state_name,
    coalesce(s.segment, 'Sin segmento') AS segment,
    p.property_payment_term_id        AS payment_term_id,
    pt.name                           AS payment_term_name,
    p.user_id                         AS salesperson_id,
    i.first_invoice_date,
    i.last_invoice_date,
    p.active
FROM silver.res_partner p
LEFT JOIN segment s ON s.partner_id = p.id
LEFT JOIN silver.account_payment_term pt ON pt.id = p.property_payment_term_id
LEFT JOIN invoiced i ON i.partner_id = p.id
WHERE p.customer_rank > 0 OR i.partner_id IS NOT NULL;

CREATE OR REPLACE TABLE gold.dim_vendor AS
SELECT p.id AS vendor_id, p.name AS vendor_name, p.ref AS vendor_ref, p.city, p.active
FROM silver.res_partner p
WHERE p.supplier_rank > 0 OR p.id IN (SELECT partner_id FROM silver.purchase_order);
