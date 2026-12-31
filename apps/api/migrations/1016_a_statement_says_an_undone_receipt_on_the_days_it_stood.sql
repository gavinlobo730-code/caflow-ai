-- Migration 1016: a statement shows a receipt, a payment, an invoice or a bill that was undone on the days it stood on the books (POST-A-975).
--
-- WHAT WAS WRONG
--   A receipt of 28 April whose cheque the bank returned on 5 May is on the ledger from the one day to the other. A customer's statement and the opening figure of the next one
--   left the receipt and its reversal out together, so a statement to 30 April asked for what the customer had paid that day, and the statement for May opened at a figure
--   the April one had not closed at. A supplier's payment, and an invoice or a bill that was cancelled later, were left out the same way.
--
-- WHAT THIS DOES
--   1. entry_undone_on(entry): the day the reversal of a posted entry is dated, or NULL where it has none. The one place that is asked.
--   2. party_opening_position, restated from migration 1007 (the last to define it): each of the four is a movement of its own day, and the other way of the day it was undone.
--      One whose reversal cannot be found stays out altogether, as it did.
--
-- No table, column or row is changed. A balance on or after the day of the reversal is what it was.
BEGIN;

CREATE OR REPLACE FUNCTION public.entry_undone_on(p_entry uuid)
 RETURNS date
 LANGUAGE sql
 STABLE
 SET search_path TO 'public', 'pg_catalog'
AS $function$
    SELECT min(je.entry_date) FROM public.journal_entries je WHERE je.reversal_of = p_entry AND je.is_posted AND je.deleted_at IS NULL;
$function$;
COMMENT ON FUNCTION public.entry_undone_on(uuid) IS 'Migration 1016: the day a posted entry was reversed on, by the date of its reversal; NULL where it was not.';
REVOKE ALL ON FUNCTION public.entry_undone_on(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.entry_undone_on(uuid) TO service_role;

CREATE OR REPLACE FUNCTION public.party_opening_position(p_firm uuid, p_client uuid, p_party uuid, p_kind text, p_before date)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
    v_my_firm  uuid;
    v_internal uuid;
    v_seed     bigint := 0;
    v_out      jsonb;
BEGIN
    IF p_kind NOT IN ('customer', 'vendor') THEN
        RAISE EXCEPTION 'party_opening_position: p_kind must be customer or vendor, got %', p_kind
            USING ERRCODE = '22023';
    END IF;

    IF auth.uid() IS NOT NULL THEN
        v_my_firm := public.get_my_firm_id();

        IF v_my_firm IS NULL THEN
            RAISE EXCEPTION 'party_opening_position: caller has no user record in this database'
                USING ERRCODE = '42501';
        END IF;

        IF p_firm IS DISTINCT FROM v_my_firm THEN
            RAISE EXCEPTION 'party_opening_position: firm % is not the caller''s firm', p_firm
                USING ERRCODE = '42501';
        END IF;

        IF NOT public.can_access_client(p_client::text) THEN
            RAISE EXCEPTION 'party_opening_position: client % is not assigned to the caller', p_client
                USING ERRCODE = '42501';
        END IF;

        v_internal := public.my_internal_client_id();
        IF v_internal IS NOT NULL
           AND p_client = v_internal
           AND COALESCE(public.get_my_role(), '') <> 'Partner' THEN
            RAISE EXCEPTION 'party_opening_position: only a Partner may read the firm''s internal client'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    IF p_kind = 'customer' THEN
        SELECT COALESCE(c.opening_balance_paise, 0) INTO v_seed
          FROM public.customers c
         WHERE c.id = p_party AND c.firm_id = p_firm AND c.client_id = p_client;
    ELSE
        SELECT COALESCE(v.opening_balance_paise, 0) INTO v_seed
          FROM public.vendors v
         WHERE v.id = p_party AND v.firm_id = p_firm AND v.client_id = p_client;
    END IF;
    v_seed := COALESCE(v_seed, 0);

    WITH ev AS (
        -- ── receivable side ──────────────────────────────────────────────────
        -- Invoice: DEBIT. Foreign leg is txn_total, falling back to the base
        -- amount, which is _ccy_view's rule for every stream below too.
        -- One cancelled since stood on the books from its day to the day it was cancelled, so it is here on the first and the other way on the second.
        SELECT m.when_on, m.dr, m.cr,
               upper(COALESCE(i.txn_currency, 'INR')) AS cur,
               COALESCE(i.txn_total, COALESCE(i.total_paise, 0)) AS txn
          FROM public.client_sales_invoices i
          CROSS JOIN LATERAL (SELECT CASE WHEN i.status = 'cancelled' THEN public.entry_undone_on(i.journal_entry_id) END AS on_day) u
          CROSS JOIN LATERAL (VALUES (i.invoice_date, COALESCE(i.total_paise, 0), 0::bigint), (u.on_day, 0::bigint, COALESCE(i.total_paise, 0))) AS m(when_on, dr, cr)
         WHERE p_kind = 'customer'
           AND i.firm_id = p_firm AND i.client_id = p_client AND i.customer_id = p_party
           AND i.deleted_at IS NULL
           AND COALESCE(i.status, '') <> 'draft' AND (COALESCE(i.status, '') <> 'cancelled' OR u.on_day IS NOT NULL)
           AND NOT i.is_opening          -- already in the seed: it is the breakup of the opening balance (POST-A-943)
           AND m.when_on < p_before

        UNION ALL
        -- Debit note: DEBIT (CGST Act §34(3) undercharge correction).
        SELECT d.debit_note_date, COALESCE(d.party_paise, d.total_paise, 0), 0::bigint,
               upper(COALESCE(d.txn_currency, 'INR')), COALESCE(d.txn_total, COALESCE(d.party_paise, d.total_paise, 0))
          FROM public.sales_debit_notes d
         WHERE p_kind = 'customer'
           AND d.firm_id = p_firm AND d.client_id = p_client AND d.customer_id = p_party
           AND d.deleted_at IS NULL
           AND COALESCE(d.status, '') NOT IN ('draft', 'cancelled')
           AND d.debit_note_date < p_before

        UNION ALL
        -- Credit note: CREDIT.
        SELECT n.credit_note_date, 0::bigint, COALESCE(n.party_paise, n.total_paise, 0),
               upper(COALESCE(n.txn_currency, 'INR')), COALESCE(n.txn_total, COALESCE(n.party_paise, n.total_paise, 0))
          FROM public.credit_notes n
         WHERE p_kind = 'customer'
           AND n.firm_id = p_firm AND n.client_id = p_client AND n.customer_id = p_party
           AND n.deleted_at IS NULL
           AND COALESCE(n.status, '') NOT IN ('draft', 'cancelled')
           AND n.credit_note_date < p_before

        UNION ALL
        -- Receipt: CREDIT, by its true AR relief — allocations at each invoice's
        -- BOOKED rate plus any unallocated excess, not the cash-rate total.
        -- receipt_allocations deliberately unfiltered on is_voided: see header.
        -- A part put against an invoice LATER came off the customer on the receipt's own day at what the advance was carried at; the
        -- difference from the invoice's booked rate is a movement of the day it was applied, the arm below (migration 955).
        -- One undone since (a cheque the bank returned) is here on its day and the other way on the day it was undone (migration 1016).
        SELECT m.when_on, m.dr, m.cr,
               upper(COALESCE(r.txn_currency, 'INR')),
               COALESCE(r.txn_amount, x.relieved)
          FROM public.receipts r
          CROSS JOIN LATERAL (SELECT COALESCE((SELECT SUM(COALESCE(ra.advance_paise, ra.allocated_paise, 0))
                                                 FROM public.receipt_allocations ra
                                                WHERE ra.receipt_id = r.id AND ra.taken_back_on IS NULL), 0)
                                   + COALESCE(r.unallocated_paise, 0) + r.refunded_paise AS relieved,
                                     CASE WHEN r.is_reversed THEN public.entry_undone_on(r.journal_entry_id) END AS undone_on) x
          CROSS JOIN LATERAL (VALUES (r.receipt_date, 0::bigint, x.relieved::bigint), (x.undone_on, x.relieved::bigint, 0::bigint)) AS m(when_on, dr, cr)
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND (NOT COALESCE(r.is_reversed, false) OR x.undone_on IS NOT NULL)
           AND m.when_on < p_before

        UNION ALL
        -- An advance put against an invoice after it was received: the exchange difference, on the day it was applied (migration 955); the other way on the day it was taken
        -- back (migration 1007); and each of those entries the other way on the day it was undone with the receipt itself (migration 1016).
        SELECT m.when_on, GREATEST(m.up, 0), GREATEST(-m.up, 0),
               upper(COALESCE(r.txn_currency, 'INR')), 0::bigint
          FROM public.receipt_allocations ra
          JOIN public.receipts r ON r.id = ra.receipt_id
          CROSS JOIN LATERAL (SELECT ra.advance_paise - ra.allocated_paise AS up) d
          CROSS JOIN LATERAL (VALUES (ra.applied_on, d.up), (ra.taken_back_on, -d.up),
                                     (CASE WHEN r.is_reversed THEN public.entry_undone_on(ra.fx_entry_id) END, -d.up),
                                     (CASE WHEN r.is_reversed THEN public.entry_undone_on(ra.take_back_entry_id) END, d.up)) AS m(when_on, up)
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND (NOT COALESCE(r.is_reversed, false) OR public.entry_undone_on(r.journal_entry_id) IS NOT NULL)
           AND ra.applied_on IS NOT NULL AND d.up <> 0
           AND m.when_on < p_before

        UNION ALL
        -- What was left of a credit note, put against another invoice: the exchange difference, on the day it was applied (migration 1006).
        SELECT ca.applied_on, GREATEST(ca.advance_paise - ca.allocated_paise, 0), GREATEST(ca.allocated_paise - ca.advance_paise, 0),
               upper(COALESCE(n.txn_currency, 'INR')), 0::bigint
          FROM public.credit_note_allocations ca
          JOIN public.credit_notes n ON n.id = ca.credit_note_id
         WHERE p_kind = 'customer'
           AND n.firm_id = p_firm AND n.client_id = p_client AND n.customer_id = p_party
           AND n.deleted_at IS NULL AND n.status = 'issued'
           AND ca.applied_on IS NOT NULL AND ca.advance_paise <> ca.allocated_paise
           AND ca.applied_on < p_before

        UNION ALL
        -- and one taken back: the same difference the other way, on the day it was (migration 1007).
        SELECT ca.taken_back_on, GREATEST(ca.allocated_paise - ca.advance_paise, 0), GREATEST(ca.advance_paise - ca.allocated_paise, 0),
               upper(COALESCE(n.txn_currency, 'INR')), 0::bigint
          FROM public.credit_note_allocations ca
          JOIN public.credit_notes n ON n.id = ca.credit_note_id
         WHERE p_kind = 'customer'
           AND n.firm_id = p_firm AND n.client_id = p_client AND n.customer_id = p_party
           AND n.deleted_at IS NULL AND n.status = 'issued'
           AND ca.taken_back_on IS NOT NULL AND ca.advance_paise <> ca.allocated_paise
           AND ca.taken_back_on < p_before

        UNION ALL
        -- A voucher of the old books that names this customer, on whichever side it moved them (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'customer'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.customer_id = p_party
           AND w.voucher_date < p_before

        UNION ALL
        -- A manual journal that names this customer, on whichever side it moved them (migration 983).
        -- in the currency of its own line: a refund of a credit in a foreign currency is in that currency (migration 1007).
        SELECT je.entry_date, jl.debit_paise, jl.credit_paise, upper(COALESCE(jl.txn_currency, 'INR')),
               CASE WHEN upper(COALESCE(jl.txn_currency, 'INR')) = 'INR' THEN jl.debit_paise + jl.credit_paise ELSE COALESCE(jl.txn_debit, 0) + COALESCE(jl.txn_credit, 0) END
          FROM public.journal_lines jl
          JOIN public.journal_entries je ON je.id = jl.journal_entry_id
         WHERE p_kind = 'customer'
           AND jl.customer_id = p_party
           AND je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
           AND je.entry_date < p_before

        -- ── payable side ─────────────────────────────────────────────────────
        UNION ALL
        -- Bill: CREDIT (increases what is owed to the vendor).
        -- One cancelled since is here on its day and the other way on the day it was cancelled, as an invoice is.
        SELECT m.when_on, m.dr, m.cr,
               upper(COALESCE(b.txn_currency, 'INR')),
               COALESCE(b.txn_net_payable, COALESCE(b.net_payable_paise, 0))
          FROM public.purchase_bills b
          CROSS JOIN LATERAL (SELECT CASE WHEN b.status = 'cancelled' THEN public.entry_undone_on(b.journal_entry_id) END AS on_day) u
          CROSS JOIN LATERAL (VALUES (b.bill_date, 0::bigint, COALESCE(b.net_payable_paise, 0)), (u.on_day, COALESCE(b.net_payable_paise, 0), 0::bigint)) AS m(when_on, dr, cr)
         WHERE p_kind = 'vendor'
           AND b.firm_id = p_firm AND b.client_id = p_client AND b.vendor_id = p_party
           AND b.deleted_at IS NULL
           AND COALESCE(b.status, '') <> 'draft' AND (COALESCE(b.status, '') <> 'cancelled' OR u.on_day IS NOT NULL)
           AND NOT b.is_opening          -- already in the seed, as above
           AND m.when_on < p_before

        UNION ALL
        -- Purchase credit note: CREDIT.
        SELECT pn.credit_note_date, 0::bigint, COALESCE(pn.party_paise, pn.total_paise, 0),
               upper(COALESCE(pn.txn_currency, 'INR')), COALESCE(pn.txn_total, COALESCE(pn.party_paise, pn.total_paise, 0))
          FROM public.purchase_credit_notes pn
         WHERE p_kind = 'vendor'
           AND pn.firm_id = p_firm AND pn.client_id = p_client AND pn.vendor_id = p_party
           AND pn.deleted_at IS NULL
           AND COALESCE(pn.status, '') NOT IN ('draft', 'cancelled')
           AND pn.credit_note_date < p_before

        UNION ALL
        -- Debit note raised on the vendor: DEBIT (reduces the payable).
        SELECT vd.debit_note_date, COALESCE(vd.party_paise, vd.total_paise, 0), 0::bigint,
               upper(COALESCE(vd.txn_currency, 'INR')), COALESCE(vd.txn_total, COALESCE(vd.party_paise, vd.total_paise, 0))
          FROM public.debit_notes vd
         WHERE p_kind = 'vendor'
           AND vd.firm_id = p_firm AND vd.client_id = p_client AND vd.vendor_id = p_party
           AND vd.deleted_at IS NULL
           AND COALESCE(vd.status, '') NOT IN ('draft', 'cancelled')
           AND vd.debit_note_date < p_before

        UNION ALL
        -- Payment: DEBIT, by its true AP relief — the cash amount plus the
        -- booked/settlement rate delta that fx_adjustments recorded. Zero for an
        -- INR payment, so this is the same number the old formula gave there.
        -- One undone since is here on its day and the other way on the day it was undone (migration 1016).
        SELECT m.when_on, m.dr, m.cr,
               upper(COALESCE(p.txn_currency, 'INR')),
               COALESCE(p.txn_amount, x.relieved)
          FROM public.purchase_payments p
          CROSS JOIN LATERAL (SELECT COALESCE(p.amount_paise, 0)
                                   + COALESCE((SELECT SUM(COALESCE(a.base_delta_paise, 0))
                                                 FROM public.fx_adjustments a
                                                WHERE a.firm_id = p_firm AND a.client_id = p_client
                                                  AND a.document_type = 'purchase_payment'
                                                  AND a.document_id = p.id), 0) AS relieved,
                                     CASE WHEN p.is_reversed THEN public.entry_undone_on(p.journal_entry_id) END AS undone_on) x
          CROSS JOIN LATERAL (VALUES (p.payment_date, x.relieved::bigint, 0::bigint), (x.undone_on, 0::bigint, x.relieved::bigint)) AS m(when_on, dr, cr)
         WHERE p_kind = 'vendor'
           AND p.firm_id = p_firm AND p.client_id = p_client AND p.vendor_id = p_party
           AND (NOT COALESCE(p.is_reversed, false) OR x.undone_on IS NOT NULL)
           AND m.when_on < p_before

        UNION ALL
        -- An advance put against a bill after it was paid: the exchange difference, on the day it was applied (migration 955); the other way on the day it was taken
        -- back (migration 1007); and each of those entries the other way on the day it was undone with the payment itself (migration 1016).
        SELECT m.when_on, GREATEST(m.up, 0), GREATEST(-m.up, 0),
               upper(COALESCE(p.txn_currency, 'INR')), 0::bigint
          FROM public.purchase_payment_allocations pa
          JOIN public.purchase_payments p ON p.id = pa.purchase_payment_id
          CROSS JOIN LATERAL (SELECT pa.allocated_paise - pa.advance_paise AS up) d
          CROSS JOIN LATERAL (VALUES (pa.applied_on, d.up), (pa.taken_back_on, -d.up),
                                     (CASE WHEN p.is_reversed THEN public.entry_undone_on(pa.fx_entry_id) END, -d.up),
                                     (CASE WHEN p.is_reversed THEN public.entry_undone_on(pa.take_back_entry_id) END, d.up)) AS m(when_on, up)
         WHERE p_kind = 'vendor'
           AND p.firm_id = p_firm AND p.client_id = p_client AND p.vendor_id = p_party
           AND (NOT COALESCE(p.is_reversed, false) OR public.entry_undone_on(p.journal_entry_id) IS NOT NULL)
           AND pa.applied_on IS NOT NULL AND d.up <> 0
           AND m.when_on < p_before

        UNION ALL
        -- What was left of a debit note, put against another bill: the exchange difference, on the day it was applied (migration 1006).
        SELECT da.applied_on, GREATEST(da.allocated_paise - da.advance_paise, 0), GREATEST(da.advance_paise - da.allocated_paise, 0),
               upper(COALESCE(vd.txn_currency, 'INR')), 0::bigint
          FROM public.debit_note_allocations da
          JOIN public.debit_notes vd ON vd.id = da.debit_note_id
         WHERE p_kind = 'vendor'
           AND vd.firm_id = p_firm AND vd.client_id = p_client AND vd.vendor_id = p_party
           AND vd.deleted_at IS NULL AND vd.status = 'issued'
           AND da.applied_on IS NOT NULL AND da.advance_paise <> da.allocated_paise
           AND da.applied_on < p_before

        UNION ALL
        -- and one taken back: the same difference the other way, on the day it was (migration 1007).
        SELECT da.taken_back_on, GREATEST(da.advance_paise - da.allocated_paise, 0), GREATEST(da.allocated_paise - da.advance_paise, 0),
               upper(COALESCE(vd.txn_currency, 'INR')), 0::bigint
          FROM public.debit_note_allocations da
          JOIN public.debit_notes vd ON vd.id = da.debit_note_id
         WHERE p_kind = 'vendor'
           AND vd.firm_id = p_firm AND vd.client_id = p_client AND vd.vendor_id = p_party
           AND vd.deleted_at IS NULL AND vd.status = 'issued'
           AND da.taken_back_on IS NOT NULL AND da.advance_paise <> da.allocated_paise
           AND da.taken_back_on < p_before

        UNION ALL
        -- A voucher of the old books that names this supplier (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'vendor'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.vendor_id = p_party
           AND w.voucher_date < p_before

        UNION ALL
        -- A manual journal that names this supplier, on whichever side it moved them (migration 983).
        -- in the currency of its own line: a refund of a credit in a foreign currency is in that currency (migration 1007).
        SELECT je.entry_date, jl.debit_paise, jl.credit_paise, upper(COALESCE(jl.txn_currency, 'INR')),
               CASE WHEN upper(COALESCE(jl.txn_currency, 'INR')) = 'INR' THEN jl.debit_paise + jl.credit_paise ELSE COALESCE(jl.txn_debit, 0) + COALESCE(jl.txn_credit, 0) END
          FROM public.journal_lines jl
          JOIN public.journal_entries je ON je.id = jl.journal_entry_id
         WHERE p_kind = 'vendor'
           AND jl.vendor_id = p_party
           AND je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
           AND je.entry_date < p_before
    ),
    signed AS (
        -- One place decides the sign, as build_statement does: receivable is
        -- debit-positive, payable is credit-positive. The foreign leg moves with
        -- the base leg, which is attach_currency_outstanding's fx_signed rule.
        SELECT cur,
               CASE WHEN p_kind = 'customer' THEN dr - cr ELSE cr - dr END AS base_delta,
               txn
          FROM ev
    ),
    per_ccy AS (
        SELECT cur,
               SUM(base_delta)::bigint AS base_paise,
               SUM(CASE WHEN base_delta >= 0 THEN txn ELSE -txn END)::bigint AS foreign_minor
          FROM signed
         GROUP BY cur
    ),
    -- The seed is booked to INR, and the INR slot must exist even when the party
    -- has no INR movements at all, or the split loses it.
    with_seed AS (
        SELECT 'INR'::text AS currency, v_seed AS base_paise, v_seed AS foreign_minor
        UNION ALL
        SELECT cur, base_paise, foreign_minor FROM per_ccy
    ),
    rolled AS (
        SELECT currency,
               SUM(base_paise)::bigint    AS base_paise,
               SUM(foreign_minor)::bigint AS foreign_minor
          FROM with_seed
         GROUP BY currency
    )
    SELECT jsonb_build_object(
               'opening_balance_paise',
               v_seed + COALESCE((SELECT SUM(base_delta) FROM signed), 0),
               'by_currency',
               COALESCE((SELECT jsonb_agg(jsonb_build_object(
                                    'currency',      currency,
                                    'base_paise',    base_paise,
                                    'foreign_minor', foreign_minor)
                                ORDER BY currency)
                           FROM rolled), '[]'::jsonb)
           )
      INTO v_out;

    RETURN v_out;
END
$function$;

COMMIT;
