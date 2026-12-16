# Phase 2 test: backdating Odoo 19 workflows through the API

Date: 2026-12-09. Odoo 19.0-20261203 Community, database `kyd_spike` (throwaway).
Test scripts: `temp_files/spike_fields.py`, `spike_flow.py`, `spike_fixups.py`.

## Decision

**Approach A works: a chronological day-by-day simulation, with dates passed in
where Odoo accepts them and written back where Odoo overwrites them.**
The fake-clock fallback (libfaketime) is not needed.

## Findings per document

| Step | Field | Behaviour in Odoo 19 | Generator action |
|---|---|---|---|
| PO create/confirm | `date_order`, `date_planned` | kept as passed | pass on create |
| PO confirm | `date_approve` | set to *now* | write after confirm (writable) |
| Receipt validate | `stock.picking.date_done`, `stock.move.date`, `stock.move.line.date` | set to *now* | write after validate (writable on done records) |
| SO confirm | `sale.order.date_order` | **overwritten with now** by `action_confirm` | write after confirm |
| SO delivery | `scheduled_date`, `date_done`, move dates | *now* | write after validate |
| Customer invoice | `invoice_date` → `date`, `invoice_date_due`, COGS lines | correct when `invoice_date` is written **before** `action_post` | write `invoice_date`, then post |
| Vendor bill | `date` | defaults to the end of the invoice month; **cannot be changed once posted** | write `invoice_date` + `date` before posting |
| Vendor bill | `invoice_date_due` | stayed at *today* even with a vendor payment term | write explicitly (allowed even when posted) |
| Payment (register wizard) | `payment_date` | respected; invoice becomes `paid`, `amount_residual = 0` immediately | pass `payment_date` |
| Inventory adjustment | `stock.quant.accounting_date` | respected in the reference; move `date` = *now* | pass `accounting_date`, write move dates |

## Other findings

- **Valuation:** `property_valuation` options are `periodic` ("at closing") and
  `real_time` ("Perpetual (at invoicing)"). With `real_time`, deliveries create
  no journal entry. COGS lines are added to the customer invoice and take the
  invoice date, so the valuation entries need no backdating.
- **AVCO works when processing in date order:** after receipts at 100 and 120,
  the cost was 110, and the next SO line got `purchase_price = 110`.
  `stock.move.value` / `remaining_value` hold the valuation (no
  `stock.valuation.layer` in 19).
- **Payments:** no "In payment" state with the default bank journal. Invoices
  go straight to `paid`. Receivables aging at a past date needs the payment
  dates (`matched_payment_ids` / reconciliation), not only `amount_residual`.
- **Invoice wizard:** `sale.advance.payment.inv` consolidates orders per
  customer by default. Pass `consolidated_billing: False` for one invoice per
  order.
- **Users:** the groups field is `group_ids` (not `groups_id`).
- **Product types:** use `type='consu'` + `is_storable=True` for stocked goods.
- **Payment terms present:** Immediate Payment, 15/21/30/45 Days, and others.
  **There is no 60-day term**, so the generator creates it.
- **XML-RPC returning None:** methods such as `stock.quant.action_apply_inventory`
  return None, which the server can't serialize. The work is already
  committed. `OdooClient.execute` now treats that fault as success.
- **Stock must be available:** the planner simulates stock per warehouse so
  that `button_validate` never needs a backorder or an immediate-transfer wizard.

## Rounding (found while loading, session 4)

- **The company uses `tax_calculation_rounding_method = 'round_globally'`**,
  which `l10n_mx` sets. `sale.order.line.price_subtotal` is rounded per line,
  but `amount_untaxed` / `amount_tax` on orders and invoices are rounded once on
  the **unrounded** sum of lines. A document total can therefore differ by a
  centavo from the sum of its line subtotals.
  **Analytics impact:** reconcile document totals (`account.move.amount_untaxed`)
  against document totals, and line sums against line sums. Mixing the two
  leaves centavo differences.
- Odoo rounds HALF-UP after a small epsilon (`float_round`), and computes the
  discounted unit price before multiplying by quantity. Python's `round()` is
  half-even. The planner reproduces Odoo's rounding (`generator/plan_simulation.money`),
  and the plan now matches Odoo to the centavo.

## Average cost and vendor bills (found during the first full load, session 4)

- **Manual cost changes are dated "now" in `product.value`.** Setting
  `standard_price` (as load-master does for the initial cost) creates a
  `product.value` record dated at the real current time. Odoo 19 recomputes
  AVCO in two ways:
  - incrementally on a receipt: `previous qty × cost + new value`;
  - **fully** in `product.product._run_average_batch(force_recompute=True)`,
    which posting a vendor bill triggers, among other things. The full
    recompute starts from the latest `product.value` and replays only the
    stock moves dated **after** it.

  With the anchor dated today, every bill posting reset the average cost to
  the initial cost. Cost of sales drifted −0.03% in two months, and the drift
  would grow with inflation.
  **Fix:** `load_master.backdate_cost_anchors` writes those `product.value`
  dates to the start of the opening-stock date, before the opening moves.
  verify-master checks this ("Cost anchors before opening stock").
  **Analytics impact:** `product.value` is Odoo 19's cost history. Read it
  with its `date`, and expect one 0001-01-01 record per product (Odoo's
  initial "None → 0" entry).
- **Purchase `invoice_status` is only `to invoice` after the receipt is
  validated.** The first full load read it before validating, so it created
  no vendor bills at all. The 14 original checks were all on the sales side
  and passed anyway. The loader now reads the status after validation and
  fails if a received PO has no bill. verify-tx now also checks bills, billed
  purchases per month, bill due dates, accounts payable and vendor payments.
- `purchase.order.action_create_invoice` on several POs creates **one bill
  per vendor** (all POs received that day). Expect fewer bills than POs.
- Bills and payments add about 9 s per working day. Measured: about 19 s per
  day in early 2025 and about 27 s on average, so the full history up to
  2026-12-08 takes 4.0 h.

## Timing (one batched simulated day)

20 SOs × 5 lines, full cycle (create, confirm, fix dates, validate deliveries,
invoice, post, pay): **5.0 s**. Breakdown: confirm 1.3 s, post 1.6 s, the
rest < 0.6 s each.
Projection for ~11k orders over ~600 working days, plus purchases: **about 1 hour**.
