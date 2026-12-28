-- Migration 975: a bill that comes late keeps its supplier's date and enters the books on a later day (POST-A-964).
--
-- WHAT WAS WRONG. A purchase bill had one date, used both as the day on the supplier's invoice and as the day it enters the books. An invoice of 28 June that arrives on 25 July,
-- after June's GSTR-3B was filed, could be entered only under a false date: its own day is inside a filed return. The credit is lawful until 30 November after the year (CGST Act
-- section 16(4)) and is claimed in a later GSTR-3B.
--
-- WHAT THIS DOES. `bill_date` stays what every ledger, return and report reads: the day the bill is in the books. `supplier_invoice_date` is the day printed on the supplier's
-- invoice, kept only where it is an EARLIER one; NULL says the two are the same day, which is every bill there is today. The clocks that run from the invoice read it
-- (`domain/purchases/supplier_date.py` names them): GSTR-2B matching, section 16(4), the 180 days of rule 37, the 45 days of the MSMED Act and the time of supply on reverse charge.
--
-- TWO FUNCTIONS ARE RESTATED, each from the migration that last defined it, with only that date changed: `itc_time_bar_candidates` (873) and `schedule_iii_ageing` (514), where a bill
-- with no due date ages from the transaction.
--
-- Additive and idempotent. Rollback: 975_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.purchase_bills ADD COLUMN IF NOT EXISTS supplier_invoice_date DATE;
COMMENT ON COLUMN public.purchase_bills.supplier_invoice_date IS
  'POST-A-964, migration 975. The day on the supplier''s invoice, kept only where it is earlier than bill_date, the day the bill is in the books. NULL: the two are the same day.';

ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_a_late_bill_is_dated_before_its_booking;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_a_late_bill_is_dated_before_its_booking
  CHECK (supplier_invoice_date IS NULL OR (supplier_invoice_date < bill_date AND NOT is_opening));

CREATE INDEX IF NOT EXISTS idx_purchase_bills_supplier_invoice_date ON public.purchase_bills (client_id, supplier_invoice_date) WHERE supplier_invoice_date IS NOT NULL;

CREATE OR REPLACE FUNCTION public.itc_time_bar_candidates(
    p_firm_id   uuid,
    p_client_id uuid,
    p_from      date,
    p_to        date,
    p_periods   text[]
) RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_catalog
AS $$
WITH main AS (
    -- The registration a row with none named belongs to: the client's own GSTIN, or, for a client with none, the first additional one
    -- (`domain/gst/registrations.belongs_to`; the rows are read in the order of their ids).
    SELECT COALESCE(
        (SELECT NULLIF(upper(btrim(c.gstin)), '') FROM public.clients c WHERE c.id = p_client_id AND c.firm_id = p_firm_id),
        (SELECT upper(btrim(r.gstin)) FROM public.client_gst_registrations r
          WHERE r.client_id = p_client_id AND r.firm_id = p_firm_id AND r.deleted_at IS NULL AND btrim(r.gstin) <> ''
          ORDER BY r.id LIMIT 1)) AS gstin
),
bills AS (
    SELECT b.id, b.vendor_id, b.bill_no, b.our_reference, COALESCE(b.supplier_invoice_date, b.bill_date) AS bill_date, b.created_at,
           COALESCE(NULLIF(upper(btrim(b.registration_gstin)), ''), (SELECT m.gstin FROM main m)) AS registration,
           COALESCE(b.is_reverse_charge, false) AS is_reverse_charge,
           COALESCE(b.igst_paise, 0) - COALESCE(b.ineligible_itc_igst_paise, 0) AS igst_paise,
           COALESCE(b.cgst_paise, 0) - COALESCE(b.ineligible_itc_cgst_paise, 0) AS cgst_paise,
           COALESCE(b.sgst_paise, 0) - COALESCE(b.ineligible_itc_sgst_paise, 0) AS sgst_paise,
           COALESCE(b.cess_paise, 0) - COALESCE(b.ineligible_itc_cess_paise, 0) AS cess_paise,
           to_char(COALESCE(b.supplier_invoice_date, b.bill_date), 'MMYYYY') AS period
      FROM public.purchase_bills b
     WHERE b.firm_id = p_firm_id
       AND b.client_id = p_client_id
       AND b.status IN ('received', 'partially_paid', 'paid')
       AND b.deleted_at IS NULL
       AND NOT COALESCE(b.is_opening, false)
       AND COALESCE(b.supplier_invoice_date, b.bill_date) BETWEEN p_from AND p_to
       AND to_char(COALESCE(b.supplier_invoice_date, b.bill_date), 'MMYYYY') = ANY (p_periods)
),
judged AS (
    SELECT bl.*,
           (bl.created_at IS NOT NULL AND h.reconciled_at IS NOT NULL AND bl.created_at <= h.reconciled_at) AS examined,
           t.rows_matched,
           COALESCE(t.blocked, false) AS blocked,
           t.reason_code,
           COALESCE(t.igst_paise, 0) AS filed_igst_paise,
           COALESCE(t.cgst_paise, 0) AS filed_cgst_paise,
           COALESCE(t.sgst_paise, 0) AS filed_sgst_paise,
           COALESCE(t.cess_paise, 0) AS filed_cess_paise
      FROM bills bl
      LEFT JOIN LATERAL (
            SELECT max(r.reconciled_at) AS reconciled_at
              FROM public.gstr2b_reconciliations r
             WHERE r.firm_id = p_firm_id AND r.client_id = p_client_id AND r.return_period = bl.period
               AND COALESCE(NULLIF(upper(btrim(r.gstin)), ''), (SELECT m.gstin FROM main m)) IS NOT DISTINCT FROM bl.registration
      ) h ON true
      LEFT JOIN LATERAL (
            SELECT count(*) AS rows_matched,
                   bool_or(upper(trim(COALESCE(g.itc_available, ''))) = 'N') AS blocked,
                   (array_agg(g.itc_unavailable_reason_code ORDER BY g.id)
                      FILTER (WHERE COALESCE(g.itc_unavailable_reason_code, '') <> ''))[1] AS reason_code,
                   sum(COALESCE(g.igst_paise, 0)) AS igst_paise,
                   sum(COALESCE(g.cgst_paise, 0)) AS cgst_paise,
                   sum(COALESCE(g.sgst_paise, 0)) AS sgst_paise,
                   sum(COALESCE(g.cess_paise, 0)) AS cess_paise
              FROM public.gstr2a_records g
             WHERE g.firm_id = p_firm_id
               AND g.client_id = p_client_id
               AND g.purchase_bill_id = bl.id
               AND g.return_period = ANY (p_periods)
      ) t ON true
     WHERE NOT bl.is_reverse_charge
       AND (bl.igst_paise <> 0 OR bl.cgst_paise <> 0 OR bl.sgst_paise <> 0 OR bl.cess_paise <> 0)
)
SELECT COALESCE(jsonb_agg(jsonb_build_object(
           'id', j.id, 'vendor_id', j.vendor_id, 'vendor_name', v.name, 'vendor_gstin', v.gstin,
           'bill_no', j.bill_no, 'our_reference', j.our_reference, 'bill_date', j.bill_date,
           'is_reverse_charge', j.is_reverse_charge, 'examined', j.examined,
           'igst_paise', j.igst_paise, 'cgst_paise', j.cgst_paise, 'sgst_paise', j.sgst_paise, 'cess_paise', j.cess_paise,
           'matched', j.rows_matched > 0, 'blocked', j.blocked, 'reason_code', COALESCE(j.reason_code, ''),
           'filed_igst_paise', j.filed_igst_paise, 'filed_cgst_paise', j.filed_cgst_paise,
           'filed_sgst_paise', j.filed_sgst_paise, 'filed_cess_paise', j.filed_cess_paise)
         ORDER BY j.bill_date, j.id), '[]'::jsonb)
  FROM judged j
  LEFT JOIN public.vendors v ON v.id = j.vendor_id AND v.firm_id = p_firm_id
 WHERE NOT j.examined
    OR j.rows_matched = 0
    OR j.blocked
    OR j.igst_paise > j.filed_igst_paise
    OR j.cgst_paise > j.filed_cgst_paise
    OR j.sgst_paise > j.filed_sgst_paise
    OR j.cess_paise > j.filed_cess_paise
$$;

CREATE OR REPLACE FUNCTION public.schedule_iii_ageing(
    p_firm   uuid,
    p_client uuid,
    p_as_of  date
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = public, pg_catalog
AS $fn$
DECLARE
    v_my_firm  uuid;
    v_internal uuid;
    v_out      jsonb;
BEGIN
    -- Restates the RLS that SECURITY DEFINER bypasses. Transcribed from
    -- post_journal_atomic (migration 271) via cash_flow_report (279) so the
    -- three cannot drift in what they consider an authorised caller.
    IF auth.uid() IS NOT NULL THEN
        v_my_firm := public.get_my_firm_id();

        IF v_my_firm IS NULL THEN
            RAISE EXCEPTION 'schedule_iii_ageing: caller has no user record in this database'
                USING ERRCODE = '42501';
        END IF;

        IF p_firm IS DISTINCT FROM v_my_firm THEN
            RAISE EXCEPTION 'schedule_iii_ageing: firm % is not the caller''s firm', p_firm
                USING ERRCODE = '42501';
        END IF;

        IF NOT public.can_access_client(p_client::text) THEN
            RAISE EXCEPTION 'schedule_iii_ageing: client % is not assigned to the caller', p_client
                USING ERRCODE = '42501';
        END IF;

        v_internal := public.my_internal_client_id();
        IF v_internal IS NOT NULL
           AND p_client = v_internal
           AND COALESCE(public.get_my_role(), '') <> 'Partner' THEN
            RAISE EXCEPTION 'schedule_iii_ageing: only a Partner may read the firm''s internal client'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    SELECT (
    WITH cut AS (
        -- Month arithmetic, not day counts: the statute says six months and one
        -- year, and Postgres clamps a month subtraction to a real date
        -- (2026-03-31 less 6 months is 2025-09-30). domain/reporting/ageing.py
        -- clamps identically; the parity test pins month-end as-of dates for
        -- exactly this reason.
        SELECT (p_as_of - interval '6 months')::date AS m6,
               (p_as_of - interval '1 year')::date   AS y1,
               (p_as_of - interval '2 years')::date  AS y2,
               (p_as_of - interval '3 years')::date  AS y3
    ),
    -- ── Trade receivables ────────────────────────────────────────────────────
    ar AS (
        SELECT COALESCE(i.outstanding_paise, 0)         AS amt,
               COALESCE(i.due_date, i.invoice_date)     AS ref,
               COALESCE(i.is_disputed, false)           AS disputed,
               COALESCE(i.considered_doubtful, false)   AS doubtful
          FROM public.client_sales_invoices i
         WHERE i.firm_id = p_firm
           AND i.client_id = p_client
           AND i.deleted_at IS NULL
           AND COALESCE(i.status, '') NOT IN ('draft', 'cancelled')
           AND i.outstanding_paise > 0
           AND i.invoice_date <= p_as_of
    ),
    ar_b AS (
        SELECT a.amt,
               CASE WHEN a.disputed AND a.doubtful     THEN 'disputed_doubtful'
                    WHEN a.disputed                    THEN 'disputed_good'
                    WHEN a.doubtful                    THEN 'undisputed_doubtful'
                    ELSE 'undisputed_good' END AS row_key,
               -- Strictly greater than the cutoff stays in the younger bucket, so
               -- an amount outstanding for EXACTLY six months is not "less than
               -- six months".
               CASE WHEN a.ref IS NULL       THEN 'lt_6m'
                    WHEN a.ref > p_as_of     THEN 'not_due'
                    WHEN a.ref > c.m6        THEN 'lt_6m'
                    WHEN a.ref > c.y1        THEN 'm6_y1'
                    WHEN a.ref > c.y2        THEN 'y1_y2'
                    WHEN a.ref > c.y3        THEN 'y2_y3'
                    ELSE 'gt_y3' END AS bucket
          FROM ar a CROSS JOIN cut c
    ),
    ar_agg AS (
        SELECT row_key, bucket, SUM(amt)::bigint AS amt
          FROM ar_b GROUP BY row_key, bucket
    ),
    ar_rows AS (
        SELECT r.key, r.ord, r.label,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'not_due'), 0)::bigint AS not_due,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'lt_6m'),   0)::bigint AS lt_6m,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'm6_y1'),   0)::bigint AS m6_y1,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'y1_y2'),   0)::bigint AS y1_y2,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'y2_y3'),   0)::bigint AS y2_y3,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'gt_y3'),   0)::bigint AS gt_y3,
               COALESCE(SUM(g.amt), 0)::bigint AS total
          FROM (VALUES
                  ('undisputed_good',     1, '(i) Undisputed Trade receivables – considered good'),
                  ('undisputed_doubtful', 2, '(ii) Undisputed Trade Receivables – considered doubtful'),
                  ('disputed_good',       3, '(iii) Disputed Trade Receivables – considered good'),
                  ('disputed_doubtful',   4, '(iv) Disputed Trade Receivables – considered doubtful')
               ) AS r(key, ord, label)
          LEFT JOIN ar_agg g ON g.row_key = r.key
         GROUP BY r.key, r.ord, r.label
    ),
    -- ── Trade payables ───────────────────────────────────────────────────────
    ap AS (
        SELECT COALESCE(b.outstanding_paise, 0)     AS amt,
               COALESCE(b.due_date, b.supplier_invoice_date, b.bill_date) AS ref,
               COALESCE(b.is_disputed, false)       AS disputed,
               v.msme_status                        AS msme,
               b.vendor_id                          AS vendor_id,
               v.name                               AS vendor_name
          FROM public.purchase_bills b
          -- Scoped to THIS client's vendors, matching the Python half's
          -- firm+client vendor fetch exactly. A bill pointing at another
          -- client's vendor row is a data-integrity fault, and the right
          -- answer to one is an unclassified balance the CA is told
          -- about — not a classification borrowed from elsewhere.
          LEFT JOIN public.vendors v ON v.id = b.vendor_id
                                    AND v.firm_id = p_firm
                                    AND v.client_id = p_client
         WHERE b.firm_id = p_firm
           AND b.client_id = p_client
           AND b.deleted_at IS NULL
           AND COALESCE(b.status, '') NOT IN ('draft', 'cancelled')
           AND b.outstanding_paise > 0
           AND b.bill_date <= p_as_of
    ),
    ap_b AS (
        SELECT a.amt, a.vendor_id, a.vendor_name,
               -- NULL msme_status produces NULL here, and a NULL row_key joins
               -- to no row: an unclassified vendor's balance never lands in
               -- "Others". Only micro and small are row (i) — MSMED s.22 and
               -- s.2(n) both stop at small, so 'medium' is Others.
               CASE WHEN a.msme IS NULL THEN NULL
                    WHEN a.disputed AND a.msme IN ('micro', 'small') THEN 'disputed_msme'
                    WHEN a.disputed                                  THEN 'disputed_others'
                    WHEN a.msme IN ('micro', 'small')                THEN 'msme'
                    ELSE 'others' END AS row_key,
               CASE WHEN a.ref IS NULL   THEN 'lt_y1'
                    WHEN a.ref > p_as_of THEN 'not_due'
                    WHEN a.ref > c.y1    THEN 'lt_y1'
                    WHEN a.ref > c.y2    THEN 'y1_y2'
                    WHEN a.ref > c.y3    THEN 'y2_y3'
                    ELSE 'gt_y3' END AS bucket
          FROM ap a CROSS JOIN cut c
    ),
    ap_agg AS (
        SELECT row_key, bucket, SUM(amt)::bigint AS amt
          FROM ap_b WHERE row_key IS NOT NULL GROUP BY row_key, bucket
    ),
    ap_rows AS (
        SELECT r.key, r.ord, r.label,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'not_due'), 0)::bigint AS not_due,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'lt_y1'),   0)::bigint AS lt_y1,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'y1_y2'),   0)::bigint AS y1_y2,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'y2_y3'),   0)::bigint AS y2_y3,
               COALESCE(SUM(g.amt) FILTER (WHERE g.bucket = 'gt_y3'),   0)::bigint AS gt_y3,
               COALESCE(SUM(g.amt), 0)::bigint AS total
          FROM (VALUES
                  ('msme',            1, '(i) MSME'),
                  ('others',          2, '(ii) Others'),
                  ('disputed_msme',   3, '(iii) Disputed dues – MSME'),
                  ('disputed_others', 4, '(iv) Disputed dues – Others')
               ) AS r(key, ord, label)
          LEFT JOIN ap_agg g ON g.row_key = r.key
         GROUP BY r.key, r.ord, r.label
    ),
    -- ── Unbilled dues ────────────────────────────────────────────────────────
    -- Both notes end "Unbilled dues shall be disclosed separately." There is no
    -- document to read: having no document is what makes a due unbilled. The
    -- accrual is a BALANCE, on an account somebody has marked, and the statute
    -- asks for one figure beside each table rather than an aged or
    -- party-attributed one — which is exactly the shape of an account balance.
    review AS (
        SELECT r.reviewed_on
          FROM public.schedule_iii_unbilled_reviews r
         WHERE r.firm_id = p_firm AND r.client_id = p_client
    ),
    -- Migration 436: a firm-level account (client_id IS NULL) is allowed on
    -- any of the firm's entries (CLAUDE.md), so an account marked here must be
    -- visible whether it belongs to this client or is shared across the firm —
    -- the read side of the write commit 862bf886 already fixed.
    unbilled_acct AS (
        SELECT a.id, a.account_code, a.account_name, a.unbilled_dues_side AS side
          FROM public.chart_of_accounts a
         WHERE a.firm_id = p_firm
           AND (a.client_id = p_client OR a.client_id IS NULL)
           AND a.unbilled_dues_side IS NOT NULL
    ),
    -- Bounded by the marked accounts' own postings, not by the ledger: the
    -- join is on account_id, so an accrual account with four entries a year
    -- reads four entries however long the client's history is. Aggregated
    -- here, in the database, which is what CLAUDE.md's reporting rule asks of
    -- any figure derived from posting lines.
    --
    -- THE SIGN IS PER SIDE. Accrued income is an asset and reads debit less
    -- credit; an accrued liability reads credit less debit. One convention for
    -- both would report every payable accrual as a negative receivable.
    --
    -- The journal join stays scoped to THIS client's own posted lines
    -- (je.client_id = p_client) even for a firm-level account: what a shared
    -- accrual account contributes to THIS client's disclosure is the sum of
    -- THIS client's own postings against it, never another client's postings
    -- to the same shared ledger row.
    unbilled_bal AS (
        SELECT ua.id, ua.account_code, ua.account_name, ua.side,
               COALESCE((
                   SELECT SUM(CASE WHEN ua.side = 'receivable'
                                   THEN jl.debit_paise - jl.credit_paise
                                   ELSE jl.credit_paise - jl.debit_paise END)
                     FROM public.journal_lines jl
                     JOIN public.journal_entries je ON je.id = jl.journal_entry_id
                    WHERE jl.account_id = ua.id
                      AND je.firm_id = p_firm
                      AND je.client_id = p_client
                      AND je.is_posted
                      AND je.deleted_at IS NULL
                      AND je.entry_date <= p_as_of), 0)::bigint AS balance
          FROM unbilled_acct ua
    ),
    -- Unclassified payables, per vendor. Bounded by the number of vendors with
    -- an open bill and no classification — which is the size of the ANSWER here,
    -- since the list IS what the caller has to act on.
    unclassified AS (
        SELECT a.vendor_id,
               COALESCE(a.vendor_name, '(vendor not found)') AS vendor_name,
               SUM(a.amt)::bigint AS amt
          FROM ap_b a WHERE a.row_key IS NULL
         GROUP BY a.vendor_id, a.vendor_name
    ),
    gaps AS (
        -- An unreviewed nil is not a nil. Zero would assert the client has no
        -- unbilled dues; NULL says nobody has looked, which is the truth until
        -- somebody records that they have.
        SELECT 1 AS ord, 'unbilled_dues_not_reviewed' AS code,
               'Schedule III requires unbilled dues to be disclosed separately '
               'under both ageing schedules, and nobody has yet been through '
               'this client''s chart of accounts to say which accounts hold '
               'them. No figure is shown, because a zero would claim there are '
               'none rather than that nobody has looked. Mark the '
               'accrued-income and accrued-liability accounts, then record the '
               'review — if there genuinely are none, recording the review '
               'discloses a nil that somebody has affirmed.' AS message
         WHERE NOT EXISTS (SELECT 1 FROM review)
        UNION ALL
        SELECT 1, 'unbilled_account_in_contra_balance',
               'An account marked as holding unbilled dues has a balance on '
               'the wrong side — accrued income in credit, or an accrued '
               'liability in debit. The figure below includes it at its real '
               '(negative) balance rather than hiding it, but a contra balance '
               'on an accrual account is usually a reversal that was posted '
               'twice or an accrual that was never released.'
         WHERE EXISTS (SELECT 1 FROM review)
           AND EXISTS (SELECT 1 FROM unbilled_bal WHERE balance < 0)
        UNION ALL
        SELECT 2, 'vendors_unclassified',
               'One or more vendors with an open bill have no MSMED '
               'classification, so their balances are excluded from both the '
               'MSME and the Others rows. Classify them before signing the '
               'note: IT Act s.43B(h) makes the micro/small distinction change '
               'taxable income, not just presentation.'
         WHERE EXISTS (SELECT 1 FROM unclassified)
        UNION ALL
        SELECT 3, 'as_at_is_current_balance',
               'Amounts are each document''s balance outstanding TODAY, aged '
               'against the requested date. A document settled between that '
               'date and today is not included, so the schedule understates '
               'the position as at that date. Run it at the reporting date for '
               'an exact figure.'
         WHERE p_as_of < (now() AT TIME ZONE 'Asia/Kolkata')::date
    )
    SELECT jsonb_build_object(
        'as_of', to_char(p_as_of, 'YYYY-MM-DD'),
        'division', 'I',
        'statute', 'Schedule III to the Companies Act 2013, as amended by MCA '
                   'Notification G.S.R. 207(E) dated 24 March 2021',
        'ageing_from', 'due date of payment; where none is specified, the date of the transaction',
        'unbilled_reviewed_on', (SELECT to_char(reviewed_on, 'YYYY-MM-DD') FROM review),
        'receivables', jsonb_build_object(
            'title', 'Trade Receivables ageing schedule',
            'buckets', jsonb_build_array(
                jsonb_build_object('key', 'not_due', 'label', 'Not due', 'prescribed', false),
                jsonb_build_object('key', 'lt_6m',   'label', 'Less than 6 months', 'prescribed', true),
                jsonb_build_object('key', 'm6_y1',   'label', '6 months - 1 year',  'prescribed', true),
                jsonb_build_object('key', 'y1_y2',   'label', '1-2 years',          'prescribed', true),
                jsonb_build_object('key', 'y2_y3',   'label', '2-3 years',          'prescribed', true),
                jsonb_build_object('key', 'gt_y3',   'label', 'More than 3 years',  'prescribed', true)),
            'rows', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                        'key', key, 'label', label,
                        'amounts', jsonb_build_object(
                            'not_due', not_due, 'lt_6m', lt_6m, 'm6_y1', m6_y1,
                            'y1_y2', y1_y2, 'y2_y3', y2_y3, 'gt_y3', gt_y3),
                        'total_paise', total) ORDER BY ord), '[]'::jsonb) FROM ar_rows),
            'column_totals', (SELECT jsonb_build_object(
                        'not_due', COALESCE(SUM(not_due), 0), 'lt_6m', COALESCE(SUM(lt_6m), 0),
                        'm6_y1', COALESCE(SUM(m6_y1), 0), 'y1_y2', COALESCE(SUM(y1_y2), 0),
                        'y2_y3', COALESCE(SUM(y2_y3), 0), 'gt_y3', COALESCE(SUM(gt_y3), 0))
                       FROM ar_rows),
            'total_paise', (SELECT COALESCE(SUM(total), 0)::bigint FROM ar_rows),
            'unbilled_dues_paise', (SELECT CASE WHEN EXISTS (SELECT 1 FROM review)
                        THEN COALESCE((SELECT SUM(balance) FROM unbilled_bal
                                        WHERE side = 'receivable'), 0)::bigint END),
            'unbilled_accounts', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                        'account_id', id, 'account_code', account_code,
                        'account_name', account_name, 'balance_paise', balance)
                        ORDER BY balance DESC, account_code COLLATE "C"), '[]'::jsonb)
                       FROM unbilled_bal WHERE side = 'receivable'
                        AND EXISTS (SELECT 1 FROM review))
        ),
        'payables', jsonb_build_object(
            'title', 'Trade Payables ageing schedule',
            'buckets', jsonb_build_array(
                jsonb_build_object('key', 'not_due', 'label', 'Not due', 'prescribed', false),
                jsonb_build_object('key', 'lt_y1',   'label', 'Less than 1 year',  'prescribed', true),
                jsonb_build_object('key', 'y1_y2',   'label', '1-2 years',         'prescribed', true),
                jsonb_build_object('key', 'y2_y3',   'label', '2-3 years',         'prescribed', true),
                jsonb_build_object('key', 'gt_y3',   'label', 'More than 3 years', 'prescribed', true)),
            'rows', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                        'key', key, 'label', label,
                        'amounts', jsonb_build_object(
                            'not_due', not_due, 'lt_y1', lt_y1, 'y1_y2', y1_y2,
                            'y2_y3', y2_y3, 'gt_y3', gt_y3),
                        'total_paise', total) ORDER BY ord), '[]'::jsonb) FROM ap_rows),
            'column_totals', (SELECT jsonb_build_object(
                        'not_due', COALESCE(SUM(not_due), 0), 'lt_y1', COALESCE(SUM(lt_y1), 0),
                        'y1_y2', COALESCE(SUM(y1_y2), 0), 'y2_y3', COALESCE(SUM(y2_y3), 0),
                        'gt_y3', COALESCE(SUM(gt_y3), 0))
                       FROM ap_rows),
            'total_paise', (SELECT COALESCE(SUM(total), 0)::bigint FROM ap_rows),
            'unclassified_paise', (SELECT COALESCE(SUM(amt), 0)::bigint FROM unclassified),
            'unclassified_vendors', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                        'vendor_id', vendor_id, 'vendor_name', vendor_name,
                        'outstanding_paise', amt) ORDER BY amt DESC, vendor_name COLLATE "C"), '[]'::jsonb)
                       FROM unclassified),
            'unbilled_dues_paise', (SELECT CASE WHEN EXISTS (SELECT 1 FROM review)
                        THEN COALESCE((SELECT SUM(balance) FROM unbilled_bal
                                        WHERE side = 'payable'), 0)::bigint END),
            'unbilled_accounts', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                        'account_id', id, 'account_code', account_code,
                        'account_name', account_name, 'balance_paise', balance)
                        ORDER BY balance DESC, account_code COLLATE "C"), '[]'::jsonb)
                       FROM unbilled_bal WHERE side = 'payable'
                        AND EXISTS (SELECT 1 FROM review))
        ),
        'gaps', (SELECT COALESCE(jsonb_agg(jsonb_build_object('code', code, 'message', message)
                        ORDER BY ord), '[]'::jsonb) FROM gaps)
    )) INTO v_out;

    RETURN v_out;
END
$fn$;

COMMIT;
