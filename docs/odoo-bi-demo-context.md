# Project Context: Odoo Advanced Analytics Demo

> Context file for an AI coding agent. Read this fully before proposing or writing code.

## 1. Who I am and why this project exists

- I'm Luis, a BI Manager based in Monterrey, Mexico. I work daily with Python (pandas, SQL, ETL pipelines, Streamlit dashboards, web scraping) and I'm comfortable with data engineering concepts (bronze/silver/gold layers, data marts, incremental loads).
- I'm starting a **BI / advanced analytics consulting business on the side**, targeting SMEs in the Monterrey metro area (distributors, wholesalers, light manufacturing, trading companies with 20–150 employees) that **already use Odoo** as their ERP.
- Value proposition: Odoo's native reporting is weak for management-level analysis. Many companies still export to Excel to understand margin, inventory, and collections. I provide a data mart + executive dashboards on top of their Odoo instance.
- This repository is the **sales demo**: a fully working analytics layer on top of a local Odoo instance loaded with realistic fictitious data. Its purpose is to show a prospect, in under 10 minutes, "this is what you'd get with your own data."

## 2. Hard constraints (non-negotiable)

1. **No employer code, data, or infrastructure.** Everything must be written from scratch. Do not suggest reusing code "from my current job," and never reference any real company's data. All data is synthetic.
2. **Built on my personal equipment and accounts only.**
3. **Limited time:** I work on this ~8–12 hours per week, evenings and weekends. Prefer small, shippable increments. Each work session should end with something that runs.
4. **Must be portable to real clients.** The extraction and transformation layers should be designed so that pointing them at a real client's Odoo is a configuration change, not a rewrite.
5. **Read-only toward Odoo** in the analytics layer. The analytics pipeline never writes to Odoo. (Only the synthetic data generator writes, and only to the local demo instance.)

## 3. Demo scope

### 3.1 Fictitious company

A Monterrey-based **wholesale distributor** (e.g., industrial supplies, hardware, or cleaning/janitorial products). Suggested profile:

- Currency: MXN. Tax: IVA 16%.
- ~300–800 products across 8–15 categories, with realistic cost/price spreads (some low-margin, some high-margin, a few margin-negative items on purpose).
- ~150–400 customers (B2B), with segments (key accounts, regular, occasional) and different payment terms (immediate, 15, 30, 60 days).
- 4–8 salespeople in 2–3 sales teams (e.g., "Monterrey Metro", "Norte", "Bajío").
- 2–3 warehouses or locations.
- 18–24 months of history: sales orders, invoices, payments, purchase orders, stock moves.
- **Planted insights** (important for the demo narrative): seasonality, one category losing margin over time, a cluster of slow-moving inventory, a few customers consistently paying late, one salesperson selling with heavy discounts, a top-20% of products driving ~80% of gross profit.

### 3.2 Dashboards (the deliverable a prospect sees)

UI labels and text **in Spanish** (Mexican business audience). Code, comments, and docs **in English**.

1. **Margen real** — gross margin by product, category, customer, salesperson, and team; trend over time; discount impact; margin-negative lines flagged.
2. **Inventario** — stock value by category/warehouse, days of inventory, rotation, aged stock buckets (0–30, 31–90, 91–180, 180+ days since last movement), dead stock list with value at risk.
3. **Cobranza** — accounts receivable aging (current, 1–30, 31–60, 61–90, 90+), DSO, top debtors, payment behavior by customer.
4. **Avance de ventas vs meta** — month-to-date pacing vs target by team/salesperson, projected month close, prior-year comparison.

Optional later: customer RFM segmentation, ABC/XYZ product classification, simple demand forecast.

### 3.3 Out of scope (for now)

- Full Odoo implementation or configuration consulting.
- Mexican electronic invoicing (CFDI/EDI) — do not install EDI modules for the demo.
- Writing data back to Odoo, custom Odoo modules (may come later).
- Multi-tenant SaaS architecture.

## 4. Proposed architecture

```
Odoo Community (Docker, PostgreSQL)
        │  read-only (XML-RPC/JSON-RPC API, or read-only Postgres user)
        ▼
extract/      → bronze: raw tables per Odoo model (Parquet or Postgres schema)
transform/    → silver: cleaned, typed, deduplicated, conformed dimensions
              → gold: star schema (facts + dims) ready for dashboards
dashboards/   → Streamlit multipage app reading gold layer
```

### 4.1 Stack

- **Odoo:** latest stable Community edition (verify the current version before starting; check model/field names against that version) via `docker compose` with PostgreSQL.
- **Python 3.11+**, pandas (or polars if justified), SQLAlchemy, `python-dotenv`.
- **Analytics storage:** a separate PostgreSQL database/schema or DuckDB. Recommend one with tradeoffs before implementing; default to DuckDB for the local demo if it simplifies things, but keep the interface swappable.
- **Dashboards:** Streamlit + Plotly.
- **Config/secrets:** `.env` file, never committed.

### 4.2 Extraction strategy

Support both, behind a common interface:
- **API mode (default for clients):** Odoo external API (XML-RPC or JSON-RPC) with `search_read`, pagination, and incremental loads by `write_date`.
- **Database mode:** direct read-only connection to Odoo's PostgreSQL, for clients who grant it (faster, but couples to Odoo's internal schema).

### 4.3 Key Odoo models (verify names/fields against the installed version)

- Sales: `sale.order`, `sale.order.line` (with the `sale_margin` module for line cost/margin), `crm.team`, `res.users`
- Customers/products: `res.partner`, `product.product`, `product.template`, `product.category`
- Accounting: `account.move`, `account.move.line`, `account.payment`, `account.payment.term`
- Inventory: `stock.quant`, `stock.move`, `stock.move.line`, `stock.warehouse`, `stock.location`, and the stock valuation model for the installed version
- Purchasing: `purchase.order`, `purchase.order.line`

Sales targets: if Odoo's native target fields are insufficient, store monthly targets in a separate CSV/table in the analytics layer.

### 4.4 Gold layer (star schema, first version)

- `fact_sales_line` (date, product, customer, salesperson, team, qty, revenue, cost, discount, margin)
- `fact_invoice_ar` (invoice, customer, issue date, due date, amount, residual, paid date)
- `fact_inventory_snapshot` (date, product, warehouse, qty, value, days since last move)
- `dim_date`, `dim_product`, `dim_customer`, `dim_salesperson`, `dim_warehouse`
- `targets_monthly`

## 5. Suggested repository structure

```
odoo-bi-demo/
├── docker/                # docker-compose for Odoo + Postgres
├── generator/             # synthetic data generator (writes to demo Odoo via API)
├── extract/               # extractors (api_mode, db_mode)
├── transform/             # silver and gold transformations
├── dashboards/            # Streamlit app (Spanish UI)
├── config/                # settings, model/field mappings per Odoo version
├── tests/                 # data quality checks and unit tests
├── run_pipeline.py        # orchestrates extract → transform
├── .env.example
└── README.md
```

## 6. Implementation phases

1. **Environment:** Odoo Community + Postgres running locally via Docker; install Sales, Invoicing/Accounting, Inventory, Purchase, and sale_margin; base company configured in MXN.
2. **Synthetic data generator:** script that creates the fictitious company through the Odoo API (products, customers, salespeople, teams, warehouses, then 18–24 months of transactions with planted insights). Must be reproducible (seeded) and re-runnable on a fresh database.
3. **Extraction:** API mode with incremental loads into bronze.
4. **Transformation:** silver and gold layers with data quality checks (row counts, nulls in keys, margin sanity, AR reconciliation vs Odoo totals).
5. **Dashboards:** the four Streamlit dashboards, with filters (date range, team, salesperson, category, warehouse).
6. **Demo polish:** a landing page summarizing key findings ("Hallazgos"), consistent styling, a 10-minute demo script, and an optional deployment to a small VPS behind basic authentication.

Each phase must end with: runnable code, a short README update, and a list of known limitations.

## 7. Quality bar

- Numbers in dashboards must reconcile with Odoo (e.g., invoiced revenue per month matches Odoo's own report within rounding).
- Generator transactions must go through Odoo's normal workflows (confirm orders, validate deliveries, post invoices, register payments) so that accounting and stock entries are consistent, rather than inserting raw rows.
- Clear naming, type hints, docstrings, logging; no hardcoded credentials.
- Prefer simple, explainable logic over clever abstractions; a prospect's technical person may review this code.

## 8. How to work with me

- Before writing large amounts of code, briefly propose the approach and tradeoffs for the current phase.
- When something depends on the Odoo version (model names, fields, modules), flag it and tell me how to verify it.
- Give me the commands to run and what output to expect, so I can validate each step quickly.
- If a choice affects portability to real client instances, call it out explicitly.
- I prefer thorough reasoning over brevity, but keep deliverables incremental.
