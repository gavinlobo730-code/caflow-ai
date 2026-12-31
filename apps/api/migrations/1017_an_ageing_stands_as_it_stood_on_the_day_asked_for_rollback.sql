-- Rollback of 1017: the two functions as they stood after 1016, and the three new ones gone.

BEGIN;

CREATE OR REPLACE FUNCTION public.schedule_iii_ageing(p_firm uuid, p_client uuid, p_as_of date)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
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
               COALESCE(i.considered_doubtful, false)   AS doubtful,
               i.credit_risk                            AS risk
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
               -- Division II's kinds of a doubtful one, and 'unsaid' where nobody has said which.
               CASE WHEN a.doubtful THEN (CASE WHEN a.disputed THEN 'disputed_' ELSE 'undisputed_' END) || COALESCE(a.risk, 'unsaid') END AS risk_key,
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
    -- The doubtful ones again, by the kind Division II asks for. Always six rows, so an answer of nil is one that was looked for.
    ar_risk AS (
        SELECT k.key, k.ord,
               COALESCE(SUM(b.amt) FILTER (WHERE b.bucket = 'not_due'), 0)::bigint AS not_due,
               COALESCE(SUM(b.amt) FILTER (WHERE b.bucket = 'lt_6m'),   0)::bigint AS lt_6m,
               COALESCE(SUM(b.amt) FILTER (WHERE b.bucket = 'm6_y1'),   0)::bigint AS m6_y1,
               COALESCE(SUM(b.amt) FILTER (WHERE b.bucket = 'y1_y2'),   0)::bigint AS y1_y2,
               COALESCE(SUM(b.amt) FILTER (WHERE b.bucket = 'y2_y3'),   0)::bigint AS y2_y3,
               COALESCE(SUM(b.amt) FILTER (WHERE b.bucket = 'gt_y3'),   0)::bigint AS gt_y3,
               COALESCE(SUM(b.amt), 0)::bigint AS total
          FROM (VALUES ('undisputed_increased', 1), ('undisputed_impaired', 2), ('undisputed_unsaid', 3),
                       ('disputed_increased', 4), ('disputed_impaired', 5), ('disputed_unsaid', 6)) AS k(key, ord)
          LEFT JOIN ar_b b ON b.risk_key = k.key
         GROUP BY k.key, k.ord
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
            'doubtful_kinds', (SELECT jsonb_agg(jsonb_build_object(
                        'key', key,
                        'amounts', jsonb_build_object(
                            'not_due', not_due, 'lt_6m', lt_6m, 'm6_y1', m6_y1,
                            'y1_y2', y1_y2, 'y2_y3', y2_y3, 'gt_y3', gt_y3),
                        'total_paise', total) ORDER BY ord) FROM ar_risk),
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
$function$;

CREATE OR REPLACE FUNCTION public.trade_payables_by_supplier_class(p_firm uuid, p_client uuid, p_dates date[])
 RETURNS jsonb
 LANGUAGE sql
 STABLE
 SET search_path TO 'public', 'pg_catalog'
AS $function$
    WITH days AS (
        SELECT DISTINCT d AS as_of FROM unnest(p_dates) AS d WHERE d IS NOT NULL
    ), bills AS (
        SELECT b.id, b.bill_date, b.vendor_id, COALESCE(b.outstanding_paise, 0) AS owed_now,
               CASE WHEN v.msme_status IN ('micro', 'small') THEN 'msme'
                    WHEN v.msme_status IS NULL THEN 'unclassified'
                    ELSE 'others' END AS supplier_class
          FROM public.purchase_bills b
          LEFT JOIN public.vendors v ON v.id = b.vendor_id AND v.firm_id = p_firm AND v.client_id = p_client
         WHERE b.firm_id = p_firm AND b.client_id = p_client
           AND b.deleted_at IS NULL AND b.status NOT IN ('draft', 'cancelled')
    ), payments AS (
        SELECT p.id, p.payment_date, p.purchase_bill_id, p.amount_paise, COALESCE(p.is_reversed, false) AS is_reversed,
               CASE WHEN p.is_reversed THEN
                   (SELECT min(r.entry_date) FROM public.journal_entries r
                     WHERE r.reversal_of = p.journal_entry_id AND r.firm_id = p_firm AND r.client_id = p_client
                       AND r.is_posted AND r.deleted_at IS NULL) END AS reversed_on
          FROM public.purchase_payments p
         WHERE p.firm_id = p_firm AND p.client_id = p_client
    ), paid AS (
        -- What each payment took off each bill, in the two shapes a payment is recorded in.
        -- A part put against the bill later (migration 955) came off it on the day it was applied.
        SELECT a.purchase_bill_id AS bill_id, COALESCE(a.applied_on, p.payment_date) AS payment_date,
               -- one taken back went onto the bill again on the day it was (migration 1007)
               p.is_reversed OR a.taken_back_on IS NOT NULL AS is_reversed, COALESCE(a.taken_back_on, p.reversed_on) AS reversed_on, a.allocated_paise AS off_paise
          FROM payments p
          JOIN public.purchase_payment_allocations a ON a.purchase_payment_id = p.id
         WHERE p.is_reversed OR a.taken_back_on IS NOT NULL OR NOT COALESCE(a.is_voided, false)
        UNION ALL
        SELECT p.purchase_bill_id, p.payment_date, p.is_reversed, p.reversed_on,
               p.amount_paise + COALESCE((SELECT sum(x.base_delta_paise) FROM public.fx_adjustments x
                                           WHERE x.firm_id = p_firm AND x.client_id = p_client
                                             AND x.document_type = 'purchase_payment' AND x.document_id = p.id), 0)
          FROM payments p
         WHERE p.purchase_bill_id IS NOT NULL
    ), moved AS (
        -- Each dated movement of a bill's balance; `off_paise` is what it took OFF, so an addition is negative.
        SELECT bill_id, payment_date AS on_date, off_paise FROM paid WHERE NOT is_reversed OR reversed_on IS NOT NULL
        UNION ALL
        SELECT bill_id, reversed_on, -off_paise FROM paid WHERE is_reversed AND reversed_on IS NOT NULL
        UNION ALL
        -- What was left of a debit note and put against another bill later came off that bill on the day it was applied (migration 1006).
        SELECT a.purchase_bill_id, COALESCE(a.applied_on, n.debit_note_date), a.allocated_paise
          FROM public.debit_note_allocations a
          JOIN public.debit_notes n ON n.id = a.debit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        -- and went onto it again on the day it was taken back (migration 1007).
        SELECT a.purchase_bill_id, a.taken_back_on, -a.allocated_paise
          FROM public.debit_note_allocations a
          JOIN public.debit_notes n ON n.id = a.debit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client AND a.taken_back_on IS NOT NULL
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT a.purchase_bill_id, n.credit_note_date, -a.allocated_paise
          FROM public.purchase_credit_note_allocations a
          JOIN public.purchase_credit_notes n ON n.id = a.credit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        -- A bill settled by a line of a manual journal (migration 983 moves `paid_paise` for it, and this never took it back; migration 1006).
        SELECT jl.settles_bill_id, je.entry_date, jl.debit_paise - jl.credit_paise
          FROM public.journal_lines jl
          JOIN public.journal_entries je ON je.id = jl.journal_entry_id
         WHERE jl.settles_bill_id IS NOT NULL AND je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
    ), owed AS (
        SELECT d.as_of, b.supplier_class, b.vendor_id,
               GREATEST(b.owed_now + COALESCE(sum(m.off_paise) FILTER (WHERE m.on_date > d.as_of), 0), 0) AS owed_paise
          FROM days d
          JOIN bills b ON b.bill_date <= d.as_of
          LEFT JOIN moved m ON m.bill_id = b.id
         GROUP BY d.as_of, b.id, b.supplier_class, b.vendor_id, b.owed_now
    )
    SELECT COALESCE(jsonb_object_agg(as_of, answer), '{}'::jsonb)
      FROM (SELECT d.as_of, jsonb_build_object(
                       'msme_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'msme'), 0),
                       'others_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'others'), 0),
                       'unclassified_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'unclassified'), 0),
                       'unclassified_suppliers', count(DISTINCT o.vendor_id)
                                                 FILTER (WHERE o.supplier_class = 'unclassified' AND o.owed_paise > 0)) AS answer
              FROM days d LEFT JOIN owed o ON o.as_of = d.as_of
             GROUP BY d.as_of) AS each_day;
$function$;

DROP FUNCTION IF EXISTS public.open_on_a_day(uuid, uuid, text, date);
DROP FUNCTION IF EXISTS public.credits_open_on(uuid, uuid, text, date);
DROP FUNCTION IF EXISTS public.documents_open_on(uuid, uuid, text, date);

COMMIT;
