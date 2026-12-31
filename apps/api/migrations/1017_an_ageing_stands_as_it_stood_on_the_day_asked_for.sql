-- Migration 1017: an ageing stands as it stood on the day asked for (POST-A-983).
--
-- WHAT WAS WRONG
--
-- The receivables and payables ageing and the Schedule III note made of them read what each document owes TODAY and used the day asked for only to age it. The note
-- for 31 March is prepared months later, and an invoice paid in May was missing from it. The two parts of Trade payables did look back (migration 867), and left out a bill
-- cancelled after the day.
--
-- WHAT THIS DOES
--
-- 1. `documents_open_on`: what each invoice or bill of a client still owed at the end of a day. It starts from what is owed now, which the schema holds as one expression
--    (migrations 278 and 1006), and puts back what came off since: money, notes, what was left of a credit, a line of a journal; and the other way what was undone or taken back
--    since. A document cancelled since stood that day. A day that is today or later is read as it is.
-- 2. `credits_open_on`: the other side of the same day: what each receipt, payment and note was worth to its party and was against no document. A part counts from the later of
--    the day it was put against a document and the day of that document, so an advance for an invoice of the next month is an advance until then.
-- 3. `open_on_a_day`: the two in one answer, which the ageing reports, the foreign exposure and the year-end restatement of foreign balances read.
-- 4. `schedule_iii_ageing` (last defined by 982) and `trade_payables_by_supplier_class` (last by 1007) read the first. Nothing else in either changes but the sentence that said the
--    note was today's.
--
-- WHAT CANNOT BE KNOWN is said by the note: no earlier due date, mark or class is kept, and a rupee receipt moved between two documents keeps no trace of the first but in the
-- edit log, so the split between two documents of one party can differ from what it was. The party's total cannot.
--
-- The three new functions are for the service role: the services that ask them have asked the caller's permission and client, and `schedule_iii_ageing` runs as its owner.

BEGIN;

CREATE OR REPLACE FUNCTION public.documents_open_on(p_firm uuid, p_client uuid, p_kind text, p_day date)
 RETURNS TABLE(document_id uuid, owed_paise bigint, owed_txn bigint)
 LANGUAGE sql
 STABLE
 SET search_path TO 'public', 'pg_catalog'
AS $function$
    WITH asked AS (
        SELECT p_day < (now() AT TIME ZONE 'Asia/Kolkata')::date AS is_past
    ), docs AS (
        SELECT i.id, COALESCE(i.outstanding_paise, 0) AS paise, COALESCE(i.txn_outstanding, 0) AS txn
          FROM public.client_sales_invoices i
         CROSS JOIN asked q
         WHERE p_kind = 'customer' AND i.firm_id = p_firm AND i.client_id = p_client
           AND i.deleted_at IS NULL AND i.invoice_date <= p_day AND COALESCE(i.status, '') <> 'draft'
           AND (COALESCE(i.status, '') <> 'cancelled' OR (q.is_past AND public.entry_undone_on(i.journal_entry_id) > p_day))
        UNION ALL
        SELECT b.id, COALESCE(b.outstanding_paise, 0), COALESCE(b.txn_outstanding, 0)
          FROM public.purchase_bills b
         CROSS JOIN asked q
         WHERE p_kind = 'vendor' AND b.firm_id = p_firm AND b.client_id = p_client
           AND b.deleted_at IS NULL AND b.bill_date <= p_day AND COALESCE(b.status, '') <> 'draft'
           AND (COALESCE(b.status, '') <> 'cancelled' OR (q.is_past AND public.entry_undone_on(b.journal_entry_id) > p_day))
    ), parts AS (
        -- What each thing took OFF a document (one that added to it is below nil), from the day it began to count to the day it stopped, if it has.
        SELECT ra.sales_invoice_id AS doc, COALESCE(ra.applied_on, r.receipt_date) AS began,
               COALESCE(ra.taken_back_on, CASE WHEN r.is_reversed THEN public.entry_undone_on(r.journal_entry_id) END) AS ended,
               COALESCE(r.is_reversed, false) OR ra.taken_back_on IS NOT NULL AS is_over, ra.allocated_paise AS paise, COALESCE(ra.allocated_txn, 0) AS txn
          FROM public.receipts r
          JOIN public.receipt_allocations ra ON ra.receipt_id = r.id
         WHERE p_kind = 'customer' AND r.firm_id = p_firm AND r.client_id = p_client
           AND (r.is_reversed OR ra.taken_back_on IS NOT NULL OR NOT COALESCE(ra.is_voided, false))
        UNION ALL
        SELECT ca.sales_invoice_id, COALESCE(ca.applied_on, n.credit_note_date), ca.taken_back_on, ca.taken_back_on IS NOT NULL, ca.allocated_paise, COALESCE(ca.allocated_txn, 0)
          FROM public.credit_note_allocations ca
          JOIN public.credit_notes n ON n.id = ca.credit_note_id
         WHERE p_kind = 'customer' AND ca.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT sa.sales_invoice_id, d.debit_note_date, NULL::date, false, -sa.allocated_paise, -COALESCE(sa.allocated_txn, 0)
          FROM public.sales_debit_note_allocations sa
          JOIN public.sales_debit_notes d ON d.id = sa.debit_note_id
         WHERE p_kind = 'customer' AND sa.firm_id = p_firm AND d.firm_id = p_firm AND d.client_id = p_client
           AND d.deleted_at IS NULL AND d.status NOT IN ('draft', 'cancelled')
        UNION ALL
        -- A payment is recorded in two shapes: with its parts, or with the one bill it paid on its own row.
        SELECT pa.purchase_bill_id, COALESCE(pa.applied_on, p.payment_date),
               COALESCE(pa.taken_back_on, CASE WHEN p.is_reversed THEN public.entry_undone_on(p.journal_entry_id) END),
               COALESCE(p.is_reversed, false) OR pa.taken_back_on IS NOT NULL, pa.allocated_paise, COALESCE(pa.allocated_txn, 0)
          FROM public.purchase_payments p
          JOIN public.purchase_payment_allocations pa ON pa.purchase_payment_id = p.id
         WHERE p_kind = 'vendor' AND p.firm_id = p_firm AND p.client_id = p_client
           AND (p.is_reversed OR pa.taken_back_on IS NOT NULL OR NOT COALESCE(pa.is_voided, false))
        UNION ALL
        SELECT p.purchase_bill_id, p.payment_date, CASE WHEN p.is_reversed THEN public.entry_undone_on(p.journal_entry_id) END, COALESCE(p.is_reversed, false),
               p.amount_paise + COALESCE((SELECT sum(x.base_delta_paise) FROM public.fx_adjustments x
                                           WHERE x.firm_id = p_firm AND x.client_id = p_client
                                             AND x.document_type = 'purchase_payment' AND x.document_id = p.id), 0), COALESCE(p.txn_amount, 0)
          FROM public.purchase_payments p
         WHERE p_kind = 'vendor' AND p.firm_id = p_firm AND p.client_id = p_client AND p.purchase_bill_id IS NOT NULL
        UNION ALL
        SELECT da.purchase_bill_id, COALESCE(da.applied_on, n.debit_note_date), da.taken_back_on, da.taken_back_on IS NOT NULL, da.allocated_paise, COALESCE(da.allocated_txn, 0)
          FROM public.debit_note_allocations da
          JOIN public.debit_notes n ON n.id = da.debit_note_id
         WHERE p_kind = 'vendor' AND da.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT na.purchase_bill_id, n.credit_note_date, NULL::date, false, -na.allocated_paise, -COALESCE(na.allocated_txn, 0)
          FROM public.purchase_credit_note_allocations na
          JOIN public.purchase_credit_notes n ON n.id = na.credit_note_id
         WHERE p_kind = 'vendor' AND na.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        -- A line of a journal that settles a document, a line of the entry that undid it being the same the other way.
        SELECT CASE WHEN p_kind = 'customer' THEN jl.settles_invoice_id ELSE jl.settles_bill_id END, je.entry_date, NULL::date, false,
               CASE WHEN p_kind = 'customer' THEN jl.credit_paise - jl.debit_paise ELSE jl.debit_paise - jl.credit_paise END, 0::bigint
          FROM public.journal_lines jl
          JOIN public.journal_entries je ON je.id = jl.journal_entry_id
         WHERE je.firm_id = p_firm AND je.client_id = p_client AND je.is_posted AND je.deleted_at IS NULL
           AND ((p_kind = 'customer' AND jl.settles_invoice_id IS NOT NULL) OR (p_kind = 'vendor' AND jl.settles_bill_id IS NOT NULL))
    ), since AS (
        -- What moved after the day. One that is over with no day for it was undone before a day was kept: it is on neither side.
        SELECT t.doc, sum(t.paise * ((t.began > p_day)::int - COALESCE((t.ended > p_day)::int, 0))) AS paise,
               sum(t.txn * ((t.began > p_day)::int - COALESCE((t.ended > p_day)::int, 0))) AS txn
          FROM parts t CROSS JOIN asked q
         WHERE q.is_past AND (NOT t.is_over OR t.ended IS NOT NULL) AND (t.began > p_day OR t.ended > p_day)
         GROUP BY t.doc
    )
    SELECT d.id, (d.paise + COALESCE(s.paise, 0))::bigint, (d.txn + COALESCE(s.txn, 0))::bigint
      FROM docs d LEFT JOIN since s ON s.doc = d.id
     WHERE d.paise + COALESCE(s.paise, 0) > 0;
$function$;

REVOKE ALL ON FUNCTION public.documents_open_on(uuid, uuid, text, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.documents_open_on(uuid, uuid, text, date) TO service_role;

CREATE OR REPLACE FUNCTION public.credits_open_on(p_firm uuid, p_client uuid, p_kind text, p_day date)
 RETURNS TABLE(kind text, document_id uuid, left_paise bigint, left_txn bigint)
 LANGUAGE sql
 STABLE
 SET search_path TO 'public', 'pg_catalog'
AS $function$
    WITH asked AS (
        SELECT p_day < (now() AT TIME ZONE 'Asia/Kolkata')::date AS is_past
    ), credits AS (
        SELECT 'receipt'::text AS kind, r.id, COALESCE(r.unallocated_paise, 0) AS paise,
               COALESCE(r.txn_amount, 0) - COALESCE(r.refunded_txn, 0)
                 - COALESCE((SELECT sum(ra.allocated_txn) FROM public.receipt_allocations ra
                              WHERE ra.receipt_id = r.id AND ra.taken_back_on IS NULL AND (r.is_reversed OR NOT COALESCE(ra.is_voided, false))), 0) AS txn
          FROM public.receipts r CROSS JOIN asked q
         WHERE p_kind = 'customer' AND r.firm_id = p_firm AND r.client_id = p_client AND r.receipt_date <= p_day
           AND (NOT COALESCE(r.is_reversed, false) OR (q.is_past AND public.entry_undone_on(r.journal_entry_id) > p_day))
        UNION ALL
        SELECT 'payment', p.id, COALESCE(p.unallocated_paise, 0),
               COALESCE(p.txn_amount, 0) - COALESCE(p.refunded_txn, 0)
                 - CASE WHEN p.purchase_bill_id IS NOT NULL THEN COALESCE(p.txn_amount, 0) ELSE COALESCE((SELECT sum(pa.allocated_txn) FROM public.purchase_payment_allocations pa
                              WHERE pa.purchase_payment_id = p.id AND pa.taken_back_on IS NULL AND (p.is_reversed OR NOT COALESCE(pa.is_voided, false))), 0) END
          FROM public.purchase_payments p CROSS JOIN asked q
         WHERE p_kind = 'vendor' AND p.firm_id = p_firm AND p.client_id = p_client AND p.payment_date <= p_day
           AND (NOT COALESCE(p.is_reversed, false) OR (q.is_past AND public.entry_undone_on(p.journal_entry_id) > p_day))
        UNION ALL
        SELECT 'credit_note', n.id, COALESCE(n.left_paise, 0), COALESCE(n.txn_total, 0) - COALESCE(n.applied_txn, 0)
          FROM public.credit_notes n
         WHERE p_kind = 'customer' AND n.firm_id = p_firm AND n.client_id = p_client AND n.deleted_at IS NULL AND n.status = 'issued' AND n.credit_note_date <= p_day
        UNION ALL
        SELECT 'debit_note', n.id, COALESCE(n.left_paise, 0), COALESCE(n.txn_total, 0) - COALESCE(n.applied_txn, 0)
          FROM public.debit_notes n
         WHERE p_kind = 'vendor' AND n.firm_id = p_firm AND n.client_id = p_client AND n.deleted_at IS NULL AND n.status = 'issued' AND n.debit_note_date <= p_day
    ), uses AS (
        -- What each credit was put to, from the day it was to the day it was taken back, if it has been.
        SELECT 'receipt'::text AS kind, r.id, GREATEST(COALESCE(ra.applied_on, r.receipt_date), i.invoice_date) AS began, ra.taken_back_on AS ended,
               COALESCE(ra.advance_paise, ra.allocated_paise) AS paise, COALESCE(ra.allocated_txn, 0) AS txn
          FROM public.receipts r
          JOIN public.receipt_allocations ra ON ra.receipt_id = r.id
          JOIN public.client_sales_invoices i ON i.id = ra.sales_invoice_id
         WHERE p_kind = 'customer' AND r.firm_id = p_firm AND r.client_id = p_client
           AND (r.is_reversed OR ra.taken_back_on IS NOT NULL OR NOT COALESCE(ra.is_voided, false))
        UNION ALL
        SELECT 'payment', p.id, GREATEST(COALESCE(pa.applied_on, p.payment_date), b.bill_date), pa.taken_back_on,
               COALESCE(pa.advance_paise, pa.allocated_paise), COALESCE(pa.allocated_txn, 0)
          FROM public.purchase_payments p
          JOIN public.purchase_payment_allocations pa ON pa.purchase_payment_id = p.id
          JOIN public.purchase_bills b ON b.id = pa.purchase_bill_id
         WHERE p_kind = 'vendor' AND p.firm_id = p_firm AND p.client_id = p_client
           AND (p.is_reversed OR pa.taken_back_on IS NOT NULL OR NOT COALESCE(pa.is_voided, false))
        UNION ALL
        SELECT 'payment', p.id, GREATEST(p.payment_date, b.bill_date), NULL::date,
               p.amount_paise + COALESCE((SELECT sum(x.base_delta_paise) FROM public.fx_adjustments x
                                           WHERE x.firm_id = p_firm AND x.client_id = p_client
                                             AND x.document_type = 'purchase_payment' AND x.document_id = p.id), 0), COALESCE(p.txn_amount, 0)
          FROM public.purchase_payments p
          JOIN public.purchase_bills b ON b.id = p.purchase_bill_id
         WHERE p_kind = 'vendor' AND p.firm_id = p_firm AND p.client_id = p_client
        UNION ALL
        SELECT 'credit_note', n.id, GREATEST(COALESCE(ca.applied_on, n.credit_note_date), i.invoice_date), ca.taken_back_on,
               COALESCE(ca.advance_paise, ca.allocated_paise), COALESCE(ca.allocated_txn, 0)
          FROM public.credit_notes n
          JOIN public.credit_note_allocations ca ON ca.credit_note_id = n.id
          JOIN public.client_sales_invoices i ON i.id = ca.sales_invoice_id
         WHERE p_kind = 'customer' AND n.firm_id = p_firm AND n.client_id = p_client AND ca.firm_id = p_firm
        UNION ALL
        SELECT 'debit_note', n.id, GREATEST(COALESCE(da.applied_on, n.debit_note_date), b.bill_date), da.taken_back_on,
               COALESCE(da.advance_paise, da.allocated_paise), COALESCE(da.allocated_txn, 0)
          FROM public.debit_notes n
          JOIN public.debit_note_allocations da ON da.debit_note_id = n.id
          JOIN public.purchase_bills b ON b.id = da.purchase_bill_id
         WHERE p_kind = 'vendor' AND n.firm_id = p_firm AND n.client_id = p_client AND da.firm_id = p_firm
        UNION ALL
        -- Money sent back, or received back, against it.
        SELECT CASE WHEN l.receipt_id IS NOT NULL THEN 'receipt' WHEN l.purchase_payment_id IS NOT NULL THEN 'payment' WHEN l.credit_note_id IS NOT NULL THEN 'credit_note' ELSE 'debit_note' END,
               COALESCE(l.receipt_id, l.purchase_payment_id, l.credit_note_id, l.debit_note_id), f.refund_date, f.reversed_on, l.carried_paise, COALESCE(l.txn_amount, 0)
          FROM public.party_refunds f
          JOIN public.party_refund_lines l ON l.refund_id = f.id
         WHERE f.firm_id = p_firm AND f.client_id = p_client
    ), since AS (
        SELECT u.kind, u.id, sum(u.paise * ((u.began > p_day)::int - COALESCE((u.ended > p_day)::int, 0))) AS paise,
               sum(u.txn * ((u.began > p_day)::int - COALESCE((u.ended > p_day)::int, 0))) AS txn
          FROM uses u CROSS JOIN asked q
         WHERE q.is_past AND (u.began > p_day OR u.ended > p_day)
         GROUP BY u.kind, u.id
    )
    SELECT c.kind, c.id, (c.paise + COALESCE(s.paise, 0))::bigint, (c.txn + COALESCE(s.txn, 0))::bigint
      FROM credits c LEFT JOIN since s ON s.kind = c.kind AND s.id = c.id
     WHERE c.paise + COALESCE(s.paise, 0) > 0;
$function$;

REVOKE ALL ON FUNCTION public.credits_open_on(uuid, uuid, text, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.credits_open_on(uuid, uuid, text, date) TO service_role;

CREATE OR REPLACE FUNCTION public.open_on_a_day(p_firm uuid, p_client uuid, p_kind text, p_day date)
 RETURNS jsonb
 LANGUAGE sql
 STABLE
 SET search_path TO 'public', 'pg_catalog'
AS $function$
    -- The two above in one answer for a report: {documents: {id: [paise, own currency]}, credits: {kind: {id: [paise, own currency]}}}. One value and not a set of rows, so
    -- the API's cap on rows cannot cut it short.
    SELECT jsonb_build_object(
        'documents', COALESCE((SELECT jsonb_object_agg(o.document_id, jsonb_build_array(o.owed_paise, o.owed_txn)) FROM public.documents_open_on(p_firm, p_client, p_kind, p_day) o), '{}'::jsonb),
        'credits', COALESCE((SELECT jsonb_object_agg(k.kind, k.held)
                               FROM (SELECT c.kind, jsonb_object_agg(c.document_id, jsonb_build_array(c.left_paise, c.left_txn)) AS held
                                       FROM public.credits_open_on(p_firm, p_client, p_kind, p_day) c GROUP BY c.kind) k), '{}'::jsonb));
$function$;

REVOKE ALL ON FUNCTION public.open_on_a_day(uuid, uuid, text, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.open_on_a_day(uuid, uuid, text, date) TO service_role;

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
        SELECT o.owed_paise                             AS amt,
               COALESCE(i.due_date, i.invoice_date)     AS ref,
               COALESCE(i.is_disputed, false)           AS disputed,
               COALESCE(i.considered_doubtful, false)   AS doubtful,
               i.credit_risk                            AS risk
          FROM public.documents_open_on(p_firm, p_client, 'customer', p_as_of) o      -- as it stood at the end of that day (migration 1017)
          JOIN public.client_sales_invoices i ON i.id = o.document_id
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
        SELECT o.owed_paise                         AS amt,
               COALESCE(b.due_date, b.supplier_invoice_date, b.bill_date) AS ref,
               COALESCE(b.is_disputed, false)       AS disputed,
               v.msme_status                        AS msme,
               b.vendor_id                          AS vendor_id,
               v.name                               AS vendor_name
          FROM public.documents_open_on(p_firm, p_client, 'vendor', p_as_of) o
          JOIN public.purchase_bills b ON b.id = o.document_id
          -- Scoped to THIS client's vendors, matching the Python half's
          -- firm+client vendor fetch exactly. A bill pointing at another
          -- client's vendor row is a data-integrity fault, and the right
          -- answer to one is an unclassified balance the CA is told
          -- about — not a classification borrowed from elsewhere.
          LEFT JOIN public.vendors v ON v.id = b.vendor_id
                                    AND v.firm_id = p_firm
                                    AND v.client_id = p_client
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
        SELECT 3, 'marks_are_todays',
               'Each amount is what was open on that date. Which receivables '
               'are disputed or doubtful, each due date and each supplier''s '
               'MSMED class are as recorded today, because no earlier one is '
               'kept. A receipt or payment in rupees moved since from one '
               'document to another counts against the one it is on now.'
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
    ), owed AS (
        -- What each bill still owed at the end of each day (migration 1017); the class is today's.
        SELECT d.as_of, b.vendor_id, o.owed_paise,
               CASE WHEN v.msme_status IN ('micro', 'small') THEN 'msme'
                    WHEN v.msme_status IS NULL THEN 'unclassified'
                    ELSE 'others' END AS supplier_class
          FROM days d
         CROSS JOIN LATERAL public.documents_open_on(p_firm, p_client, 'vendor', d.as_of) o
          JOIN public.purchase_bills b ON b.id = o.document_id
          LEFT JOIN public.vendors v ON v.id = b.vendor_id AND v.firm_id = p_firm AND v.client_id = p_client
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

COMMIT;
