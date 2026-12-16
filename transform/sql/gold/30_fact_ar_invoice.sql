-- fact_ar_invoice: one row per posted customer invoice or credit note (receivables).
-- Amounts include IVA (what the customer owes). The paid date is the latest
-- reconciliation date of the invoice's receivable line(s).
-- Aging is "as of" gold.meta_freshness.data_as_of. Because there are no partial
-- payments in the demo, AR as of any past date D can also be computed from
-- invoice_date <= D AND (paid_date IS NULL OR paid_date > D).
CREATE OR REPLACE TABLE gold.fact_ar_invoice AS
WITH receivable AS (
    SELECT id AS line_id, move_id
    FROM silver.account_move_line
    WHERE display_type = 'payment_term'
),
partial_side AS (   -- each reconciliation touches two lines: list both sides
    SELECT debit_move_id AS line_id, max_date FROM silver.account_partial_reconcile
    UNION ALL
    SELECT credit_move_id, max_date FROM silver.account_partial_reconcile
),
settled AS (
    SELECT r.move_id, max(ps.max_date) AS last_reconcile_date
    FROM receivable r
    JOIN partial_side ps ON ps.line_id = r.line_id
    GROUP BY 1
),
inv AS (
    SELECT
        m.id                          AS invoice_id,
        m.name                        AS invoice_number,
        m.move_type,
        m.commercial_partner_id       AS customer_id,
        m.invoice_user_id             AS salesperson_id,
        m.team_id,
        m.invoice_date,
        m.invoice_date_due            AS due_date,
        m.invoice_payment_term_id     AS payment_term_id,
        pt.name                       AS payment_term_name,
        m.amount_untaxed_signed       AS amount_untaxed,
        m.amount_total_signed         AS amount_total,
        m.amount_residual_signed      AS amount_residual,
        m.payment_state,
        CASE WHEN m.amount_residual_signed = 0 THEN s.last_reconcile_date END AS paid_date
    FROM silver.account_move m
    LEFT JOIN settled s ON s.move_id = m.id
    LEFT JOIN silver.account_payment_term pt ON pt.id = m.invoice_payment_term_id
    WHERE m.state = 'posted' AND m.move_type IN ('out_invoice', 'out_refund')
)
SELECT
    inv.*,
    date_diff('day', invoice_date, paid_date)      AS days_to_pay,
    date_diff('day', due_date, paid_date)          AS days_paid_after_due,   -- negative = early
    CASE WHEN amount_residual <> 0 THEN date_diff('day', due_date, f.data_as_of) END AS days_past_due,
    CASE
        WHEN amount_residual = 0 THEN 'Pagada'
        WHEN date_diff('day', due_date, f.data_as_of) <= 0 THEN 'Al corriente'
        WHEN date_diff('day', due_date, f.data_as_of) <= 30 THEN '1-30'
        WHEN date_diff('day', due_date, f.data_as_of) <= 60 THEN '31-60'
        WHEN date_diff('day', due_date, f.data_as_of) <= 90 THEN '61-90'
        ELSE '90+'
    END                                            AS aging_bucket
FROM inv, gold.meta_freshness f;
