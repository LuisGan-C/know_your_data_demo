"""The tiny hand-checked gold schema shared by the metrics and dashboard tests.

Data as of 2026-03-15, numbers small enough to check by hand. It needs no warehouse,
so tests built on it run anywhere (CI). `create_fixture_gold(con)` fills an in-memory
connection; `write_fixture_gold(path)` writes it to a DuckDB file (the dashboards read a
file through KYD_DUCKDB_PATH).
"""

from __future__ import annotations

from pathlib import Path

import duckdb

FIXTURE_SQL = """
CREATE SCHEMA gold;
CREATE TABLE gold.meta_freshness AS
    SELECT DATE '2026-03-15' AS data_as_of, DATE '2025-01-02' AS history_start;

CREATE TABLE gold.dim_date AS
SELECT CAST(d AS DATE) AS date, year(d) AS year, quarter(d) AS quarter, month(d) AS month,
       CAST(date_trunc('month', d) AS DATE) AS month_start, last_day(CAST(d AS DATE)) AS month_end,
       strftime(d, '%Y-%m') AS year_month, year(d) || '-T' || quarter(d) AS year_quarter,
       isodow(d) AS day_of_week
FROM generate_series(TIMESTAMP '2025-01-01', TIMESTAMP '2026-12-31', INTERVAL 1 DAY) AS t(d);

CREATE TABLE gold.dim_product (product_id INT, product_code VARCHAR, product_name VARCHAR, category_name VARCHAR);
INSERT INTO gold.dim_product VALUES (1, 'P1', 'Taladro', 'Herramienta'), (2, 'P2', 'Escoba', 'Limpieza');
CREATE TABLE gold.dim_customer (customer_id INT, customer_name VARCHAR, segment VARCHAR);
INSERT INTO gold.dim_customer VALUES (10, 'Cliente A', 'Cuenta clave'), (11, 'Cliente B', 'Regular');
CREATE TABLE gold.dim_salesperson (salesperson_id INT, salesperson_name VARCHAR, login VARCHAR, team_id INT);
INSERT INTO gold.dim_salesperson VALUES (100, 'Ana', 'ana', 1), (101, 'Beto', 'beto', 2);
CREATE TABLE gold.dim_team (team_id INT, team_name VARCHAR);
INSERT INTO gold.dim_team VALUES (1, 'Norte'), (2, 'Sur');
CREATE TABLE gold.dim_warehouse (warehouse_id INT, warehouse_code VARCHAR, warehouse_name VARCHAR);
INSERT INTO gold.dim_warehouse VALUES (1000, 'MTY', 'CEDIS'), (1001, 'SLW', 'Saltillo');
CREATE TABLE gold.dim_vendor (vendor_id INT, vendor_name VARCHAR);
INSERT INTO gold.dim_vendor VALUES (5000, 'Proveedor X');

CREATE TABLE gold.fact_sales_line (invoice_id INT, move_type VARCHAR, invoice_date DATE, customer_id INT,
    salesperson_id INT, team_id INT, product_id INT, warehouse_id INT, qty DOUBLE, gross_amount DOUBLE,
    discount_amount DOUBLE, revenue DOUBLE, cost DOUBLE, gross_margin DOUBLE);
INSERT INTO gold.fact_sales_line
SELECT *, revenue - cost FROM (VALUES
    (1, 'out_invoice', DATE '2026-01-10', 10, 100, 1, 1, 1000,  2.0, 1000.0, 100.0, 900.0, 600.0),
    (1, 'out_invoice', DATE '2026-01-10', 10, 100, 1, 2, 1000, 10.0,  200.0,   0.0, 200.0, 100.0),
    (2, 'out_invoice', DATE '2026-02-20', 11, 101, 2, 1, 1001,  1.0,  500.0,  50.0, 450.0, 300.0),
    (3, 'out_invoice', DATE '2026-03-10', 10, 100, 1, 2, 1000,  5.0,  100.0,   0.0, 100.0, 120.0),
    (4, 'out_refund',  DATE '2026-03-12', 11, 101, 2, 1, 1001, -1.0, -500.0, -50.0, -450.0, -300.0),
    (5, 'out_invoice', DATE '2025-01-15', 10, 100, 1, 1, 1000,  1.0,  400.0,   0.0, 400.0, 250.0),
    (6, 'out_invoice', DATE '2025-12-28', 11, 101, 2, 2, 1001,  3.0,   60.0,   0.0,  60.0,  30.0)
) v(invoice_id, move_type, invoice_date, customer_id, salesperson_id, team_id, product_id, warehouse_id,
    qty, gross_amount, discount_amount, revenue, cost);

CREATE TABLE gold.fact_ar_invoice (invoice_id INT, customer_id INT, salesperson_id INT, team_id INT,
    invoice_date DATE, due_date DATE, amount_total DOUBLE, paid_date DATE);
INSERT INTO gold.fact_ar_invoice VALUES
    (1, 10, 100, 1, DATE '2026-01-10', DATE '2026-02-09', 1276.0, DATE '2026-02-05'),
    (2, 11, 101, 2, DATE '2026-02-20', DATE '2026-03-22',  522.0, NULL),
    (3, 10, 100, 1, DATE '2026-03-10', DATE '2026-03-10',  116.0, NULL),
    (5, 10, 100, 1, DATE '2025-01-15', DATE '2025-02-14',  464.0, NULL),
    (6, 11, 101, 2, DATE '2025-12-28', DATE '2026-01-27',   69.6, DATE '2026-03-01');

CREATE TABLE gold.fact_inventory_snapshot (snapshot_date DATE, product_id INT, warehouse_id INT,
    qty DOUBLE, value DOUBLE, days_since_last_move INT);
INSERT INTO gold.fact_inventory_snapshot VALUES
    (DATE '2026-01-31', 1, 1000,  10.0, 3000.0,  20), (DATE '2026-01-31', 2, 1000, 100.0, 1000.0, 200),
    (DATE '2026-02-28', 1, 1000,   8.0, 2400.0,  10), (DATE '2026-02-28', 2, 1000, 100.0, 1000.0, 228),
    (DATE '2026-03-15', 1, 1000,   6.0, 1800.0,   5), (DATE '2026-03-15', 2, 1000, 100.0, 1000.0, 243),
    (DATE '2026-03-15', 2, 1001,  50.0,  500.0, 250);

CREATE TABLE gold.targets_monthly (month_start DATE, salesperson_login VARCHAR, salesperson_id INT,
    team_id INT, target_amount DOUBLE);
INSERT INTO gold.targets_monthly VALUES
    (DATE '2026-01-01', 'ana', 100, 1, 1000.0), (DATE '2026-01-01', 'beto', 101, 2, 800.0),
    (DATE '2026-02-01', 'ana', 100, 1, 1000.0), (DATE '2026-02-01', 'beto', 101, 2, 800.0),
    (DATE '2026-03-01', 'ana', 100, 1, 1000.0), (DATE '2026-03-01', 'beto', 101, 2, 800.0);

CREATE TABLE gold.fact_purchase_line (order_date DATE, vendor_id INT, product_id INT, warehouse_id INT,
    amount_untaxed DOUBLE);
INSERT INTO gold.fact_purchase_line VALUES (DATE '2026-02-01', 5000, 1, 1000, 5000.0);

-- Columns the insight functions read, derived like the real gold build does.
ALTER TABLE gold.dim_customer ADD COLUMN salesperson_id INT;
ALTER TABLE gold.dim_customer ADD COLUMN payment_term_name VARCHAR;
UPDATE gold.dim_customer SET salesperson_id = CASE customer_id WHEN 10 THEN 100 ELSE 101 END,
                             payment_term_name = '30 días';
ALTER TABLE gold.fact_ar_invoice ADD COLUMN move_type VARCHAR DEFAULT 'out_invoice';
ALTER TABLE gold.fact_ar_invoice ADD COLUMN days_to_pay INT;
ALTER TABLE gold.fact_ar_invoice ADD COLUMN days_paid_after_due INT;
UPDATE gold.fact_ar_invoice SET days_to_pay = date_diff('day', invoice_date, paid_date),
                                days_paid_after_due = date_diff('day', due_date, paid_date);
ALTER TABLE gold.fact_inventory_snapshot ADD COLUMN last_move_date DATE;
ALTER TABLE gold.fact_inventory_snapshot ADD COLUMN aging_bucket VARCHAR;
UPDATE gold.fact_inventory_snapshot SET
    last_move_date = snapshot_date - days_since_last_move,
    aging_bucket = CASE WHEN days_since_last_move <= 30 THEN '0-30' WHEN days_since_last_move <= 90 THEN '31-90'
                        WHEN days_since_last_move <= 180 THEN '91-180' ELSE '180+' END;
"""


def create_fixture_gold(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(FIXTURE_SQL)


def write_fixture_gold(path: Path) -> Path:
    """Write the fixture to a fresh DuckDB file (replacing any old one) and return its path.

    Don't name the file gold.duckdb: a database takes its file's name, which would make
    `gold.<table>` ambiguous with the schema.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = duckdb.connect(str(path))
    try:
        create_fixture_gold(con)
    finally:
        con.close()
    return path
