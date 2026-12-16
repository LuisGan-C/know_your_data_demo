# D-13: Cost of sales in gold

- **Status:** accepted, 2026-12-11 (Phase 4a)
- **Applies to:** `gold.fact_sales_line.cost` and everything built on it (gross margin, margin %, negative-margin lines, Pareto)

## Context

Margin by product, customer, salesperson and category needs a cost **per invoice line**.
Odoo 19 holds three versions of the cost of goods sold. On the demo all three agree to the centavo (130,793,664.53 MXN, checked 2026-12-11):

| Source | Grain | Notes |
|---|---|---|
| `sale.order.line.purchase_price` × quantity (`sale_margin` module) | sales line | AVCO unit cost when the order was confirmed. Every invoice line links to exactly one sales line (`sale_line_ids`). |
| COGS journal lines on the invoice (`display_type = 'cogs'`) | invoice, per product | The accounting truth in the GL. They are not linked one-to-one to the product lines, so matching them by invoice + product is ambiguous when an invoice repeats a product. Missing with periodic valuation or older setups. |
| `stock.move.value` of the delivery | stock move | Odoo 19 only (≤ 18 uses `stock.valuation.layer`). Partial deliveries and returns complicate the link to invoice lines. |

## Decision

`cost = invoiced quantity (signed) × the linked sales line's purchase_price`.
When an invoice line has no sales line, or `sale_margin` is not installed, use the product's current cost (`standard_price`). `fact_sales_line.cost_source` records which rule was applied (`sale_line` | `product_cost`).

A data-quality check (`tests/dq/test_reconciliation.py::test_cost_of_sales_equals_gl_cogs`) requires the gold total to equal the GL COGS lines within 1 MXN. Odoo rounds each COGS line to the centavo, while gold keeps the exact product.

## Alternatives rejected

- **COGS journal lines as the line cost:** accounting-exact, but they can't be assigned to product lines reliably, and they depend on the valuation setup.
- **Stock move values:** version-specific, and the link to invoices is indirect.

## Consequences

- Works the same on Odoo 17, 18 and 19 (`sale_margin` exists in all three).
- If a client changes a product's cost between order confirmation and invoicing, gold uses the cost at confirmation, as Odoo's own margin report does. The GL check reveals any material drift.
- `product_cost` fallback lines use *today's* cost and are less precise. The share of revenue they cover should be shown on the Observabilidad page (Phase 9).
