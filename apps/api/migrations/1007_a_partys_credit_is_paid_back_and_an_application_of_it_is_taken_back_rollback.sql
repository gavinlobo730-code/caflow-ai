-- Rollback of migration 1007. It refuses while a refund stands or an application was taken back: the books hold their entries, and without the columns the credits would read as unused.
BEGIN;

DO $$
BEGIN
  IF to_regclass('public.party_refunds') IS NOT NULL THEN
    IF EXISTS (SELECT 1 FROM public.party_refunds) THEN
      RAISE EXCEPTION 'migration 1007 is not rolled back: refunds have been recorded';
    END IF;
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'receipt_allocations' AND column_name = 'taken_back_on') THEN
    IF EXISTS (SELECT 1 FROM public.receipt_allocations WHERE taken_back_on IS NOT NULL) OR EXISTS (SELECT 1 FROM public.purchase_payment_allocations WHERE taken_back_on IS NOT NULL)
       OR EXISTS (SELECT 1 FROM public.credit_note_allocations WHERE taken_back_on IS NOT NULL) OR EXISTS (SELECT 1 FROM public.debit_note_allocations WHERE taken_back_on IS NOT NULL) THEN
      RAISE EXCEPTION 'migration 1007 is not rolled back: an application has been taken back';
    END IF;
  END IF;
END $$;

CREATE OR REPLACE FUNCTION public.assert_journal_lines_belong_to_the_client()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
    v_bad text;
    v_bad_cc text;
    v_wrong text;
BEGIN
    -- ONE anti-join over the whole statement. A line is bad when no account
    -- exists that is BOTH the named id and inside the entry's firm and client.
    SELECT string_agg(DISTINCT nl.account_id::text, ', ')
      INTO v_bad
      FROM new_lines nl
      JOIN public.journal_entries je ON je.id = nl.journal_entry_id
      LEFT JOIN public.chart_of_accounts coa
             ON coa.id = nl.account_id
            AND coa.firm_id = je.firm_id
            AND (coa.client_id = je.client_id OR coa.client_id IS NULL)
     WHERE coa.id IS NULL;

    IF v_bad IS NOT NULL THEN
        RAISE EXCEPTION
            'journal line account(s) % do not belong to this entry''s firm and client',
            v_bad
            USING ERRCODE = '42501';
    END IF;

    -- ACC-13, migration 418. THE SAME HOLE, ON THE SAME TABLE, FOR THE SAME
    -- REASON: `journal_lines.cost_centre_id` carries only a global FK to
    -- `cost_centres(id)`, so without this every cost centre in the database
    -- satisfies it and one firm's voucher can be tagged with another firm's
    -- department. It is here rather than in each posting function for 360's
    -- own reason: a rule enforced in twenty-six places is a rule with
    -- twenty-six chances to be forgotten.
    --
    -- A NULL cost centre PASSES, and must: it is the norm. A bank leg and a
    -- tax leg belong to no department, and a client who does not use the
    -- dimension has NULL on every line.
    --
    -- The client match is EXACT, with no `IS NULL` arm — unlike the account
    -- join above, which allows a firm-level account. A cost centre divides
    -- ONE CLIENT's own operations; a firm-level one would be a department of
    -- the practice, which is not what this dimension is for and which
    -- `cost_centres.client_id NOT NULL` forbids anyway.
    SELECT string_agg(DISTINCT nl.cost_centre_id::text, ', ')
      INTO v_bad_cc
      FROM new_lines nl
      JOIN public.journal_entries je ON je.id = nl.journal_entry_id
      LEFT JOIN public.cost_centres cc
             ON cc.id = nl.cost_centre_id
            AND cc.firm_id = je.firm_id
            AND cc.client_id = je.client_id
     WHERE nl.cost_centre_id IS NOT NULL
       AND cc.id IS NULL;

    IF v_bad_cc IS NOT NULL THEN
        RAISE EXCEPTION
            'journal line cost centre(s) % do not belong to this entry''s firm and client',
            v_bad_cc
            USING ERRCODE = '42501';
    END IF;
    -- 983: a line may name the customer or the supplier it moves and the document it settles, on a manual journal and its reversal only: every other entry
    -- has a document that names its party already. The names are this client's, the document is that party's own, and a line settles by crediting a customer
    -- or debiting a supplier (a reversal has the sides the other way round, which is what gives the settlement back).
    SELECT string_agg(DISTINCT CASE
             WHEN COALESCE(je.source_type, '') NOT IN ('manual', 'gst_tds') THEN 'only a manual journal or tax deducted under GST names a party on its lines'
             WHEN nl.customer_id IS NOT NULL AND c.id IS NULL THEN 'the customer is not one of this client''s'
             WHEN nl.vendor_id IS NOT NULL AND v.id IS NULL THEN 'the supplier is not one of this client''s'
             WHEN nl.settles_invoice_id IS NOT NULL AND i.id IS NULL THEN 'the invoice is not one of that customer''s'
             WHEN nl.settles_bill_id IS NOT NULL AND b.id IS NULL THEN 'the bill is not one of that supplier''s'
             WHEN je.reversal_of IS NULL AND nl.settles_invoice_id IS NOT NULL AND nl.credit_paise <= 0 THEN 'an invoice is settled by a credit'
             WHEN je.reversal_of IS NULL AND nl.settles_bill_id IS NOT NULL AND nl.debit_paise <= 0 THEN 'a bill is settled by a debit'
           END, '; ')
      INTO v_wrong
      FROM new_lines nl
      JOIN public.journal_entries je ON je.id = nl.journal_entry_id
      LEFT JOIN public.customers c ON c.id = nl.customer_id AND c.firm_id = je.firm_id AND c.client_id = je.client_id
      LEFT JOIN public.vendors   v ON v.id = nl.vendor_id   AND v.firm_id = je.firm_id AND v.client_id = je.client_id
      LEFT JOIN public.client_sales_invoices i ON i.id = nl.settles_invoice_id AND i.firm_id = je.firm_id AND i.client_id = je.client_id AND i.customer_id = nl.customer_id
      LEFT JOIN public.purchase_bills        b ON b.id = nl.settles_bill_id    AND b.firm_id = je.firm_id AND b.client_id = je.client_id AND b.vendor_id = nl.vendor_id
     WHERE nl.customer_id IS NOT NULL OR nl.vendor_id IS NOT NULL;

    IF v_wrong IS NOT NULL THEN
        RAISE EXCEPTION 'JOURNAL_PARTY: %', v_wrong USING ERRCODE = '42501';
    END IF;
    RETURN NULL;
END $function$;

CREATE OR REPLACE FUNCTION public.party_ledger_as_at(p_firm uuid, p_client uuid, p_account uuid, p_as_of date)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
  v_rows jsonb;
  v_att  bigint;
  v_un   bigint;
BEGIN
  WITH lines AS (
      SELECT je.source_type,
             je.source_id,
             je.id AS entry_id,
             jl.line_order,
             jl.customer_id AS named_customer,
             jl.vendor_id AS named_vendor,
             jl.debit_paise,
             jl.credit_paise
      FROM public.journal_lines jl
      JOIN public.journal_entries je ON je.id = jl.journal_entry_id
      WHERE je.firm_id    = p_firm
        AND je.client_id  = p_client
        AND jl.account_id = p_account
        AND je.is_posted
        AND je.deleted_at IS NULL
        AND je.entry_date <= p_as_of
  ),
  resolved AS (
      SELECT l.debit_paise,
             l.credit_paise,
             l.source_type,
             CASE l.source_type
                 WHEN 'sales_invoice'    THEN (SELECT customer_id FROM public.client_sales_invoices WHERE id = l.source_id)
                 WHEN 'credit_note'      THEN (SELECT customer_id FROM public.credit_notes          WHERE id = l.source_id)
                 WHEN 'sales_debit_note' THEN (SELECT customer_id FROM public.sales_debit_notes     WHERE id = l.source_id)
                 WHEN 'receipt'          THEN (SELECT customer_id FROM public.receipts              WHERE id = l.source_id)
                 -- A manual journal names its party on the line itself, or names nobody (migration 983).
                 WHEN 'manual'           THEN l.named_customer
                 -- Tax deducted under GST names its party the same way (migration 1004).
                 WHEN 'gst_tds'          THEN l.named_customer
                 -- A voucher of the old books can name several parties, so it is asked for the very line (migration 944).
                 WHEN 'carried_over_voucher' THEN (SELECT w.customer_id FROM public.carried_over_vouchers v
                                                     JOIN public.carried_over_voucher_parties w ON w.voucher_id = v.id
                                                    WHERE v.journal_entry_id = l.entry_id AND w.line_order = l.line_order)
             END AS customer_id,
             CASE l.source_type
                 WHEN 'purchase_bill'        THEN (SELECT vendor_id FROM public.purchase_bills        WHERE id = l.source_id)
                 WHEN 'debit_note'           THEN (SELECT vendor_id FROM public.debit_notes           WHERE id = l.source_id)
                 WHEN 'purchase_credit_note' THEN (SELECT vendor_id FROM public.purchase_credit_notes WHERE id = l.source_id)
                 WHEN 'purchase_payment'     THEN (SELECT vendor_id FROM public.purchase_payments     WHERE id = l.source_id)
                 WHEN 'manual'               THEN l.named_vendor
                 WHEN 'gst_tds'              THEN l.named_vendor
                 WHEN 'carried_over_voucher' THEN (SELECT w.vendor_id FROM public.carried_over_vouchers v
                                                     JOIN public.carried_over_voucher_parties w ON w.voucher_id = v.id
                                                    WHERE v.journal_entry_id = l.entry_id AND w.line_order = l.line_order)
             END AS vendor_id
      FROM lines l
  ),
  grouped AS (
      -- Customers.
      SELECT r.customer_id                          AS party_id,
             COALESCE(c.name, '(unnamed)')          AS party_name,
             'customer'::text                       AS party_kind,
             NULL::text                             AS unattributed_source,
             SUM(r.debit_paise)::bigint             AS debit_paise,
             SUM(r.credit_paise)::bigint            AS credit_paise
      FROM resolved r LEFT JOIN public.customers c ON c.id = r.customer_id
      WHERE r.customer_id IS NOT NULL
      GROUP BY r.customer_id, c.name

      UNION ALL
      -- Vendors.
      SELECT r.vendor_id, COALESCE(v.name, '(unnamed)'), 'vendor', NULL::text,
             SUM(r.debit_paise)::bigint, SUM(r.credit_paise)::bigint
      FROM resolved r LEFT JOIN public.vendors v ON v.id = r.vendor_id
      WHERE r.vendor_id IS NOT NULL
      GROUP BY r.vendor_id, v.name

      UNION ALL
      -- Everything the map could not attribute, grouped by the source it DID
      -- carry. Never dropped: these rows are what makes the parts sum to the
      -- account, and each source kind is its own row because the five reasons
      -- are not interchangeable.
      SELECT NULL::uuid, ''::text, NULL::text,
             COALESCE(r.source_type, ''),
             SUM(r.debit_paise)::bigint, SUM(r.credit_paise)::bigint
      FROM resolved r
      WHERE r.customer_id IS NULL AND r.vendor_id IS NULL
      GROUP BY COALESCE(r.source_type, '')
  )
  SELECT
      COALESCE(jsonb_agg(to_jsonb(g) ORDER BY
          (g.party_id IS NULL),                       -- parties first
          abs(g.debit_paise - g.credit_paise) DESC,   -- then by size
          g.party_name, g.unattributed_source), '[]'::jsonb),
      COALESCE(SUM(g.debit_paise - g.credit_paise) FILTER (WHERE g.party_id IS NOT NULL), 0),
      COALESCE(SUM(g.debit_paise - g.credit_paise) FILTER (WHERE g.party_id IS NULL), 0)
  INTO v_rows, v_att, v_un
  FROM grouped g;

  RETURN jsonb_build_object(
      'as_of',              to_char(p_as_of, 'YYYY-MM-DD'),
      'account_id',         p_account,
      'rows',               v_rows,
      'attributed_paise',   v_att,
      'unattributed_paise', v_un
  );
END;
$function$;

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
        SELECT i.invoice_date AS when_on,
               COALESCE(i.total_paise, 0) AS dr, 0::bigint AS cr,
               upper(COALESCE(i.txn_currency, 'INR')) AS cur,
               COALESCE(i.txn_total, COALESCE(i.total_paise, 0)) AS txn
          FROM public.client_sales_invoices i
         WHERE p_kind = 'customer'
           AND i.firm_id = p_firm AND i.client_id = p_client AND i.customer_id = p_party
           AND i.deleted_at IS NULL
           AND COALESCE(i.status, '') NOT IN ('draft', 'cancelled')
           AND NOT i.is_opening          -- already in the seed: it is the breakup of the opening balance (POST-A-943)
           AND i.invoice_date < p_before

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
        SELECT r.receipt_date, 0::bigint,
               COALESCE((SELECT SUM(COALESCE(ra.advance_paise, ra.allocated_paise, 0))
                           FROM public.receipt_allocations ra
                          WHERE ra.receipt_id = r.id), 0)
             + COALESCE(r.unallocated_paise, 0),
               upper(COALESCE(r.txn_currency, 'INR')),
               COALESCE(r.txn_amount,
                        COALESCE((SELECT SUM(COALESCE(ra.advance_paise, ra.allocated_paise, 0))
                                    FROM public.receipt_allocations ra
                                   WHERE ra.receipt_id = r.id), 0)
                      + COALESCE(r.unallocated_paise, 0))
          FROM public.receipts r
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND NOT COALESCE(r.is_reversed, false)
           AND r.receipt_date < p_before

        UNION ALL
        -- An advance put against an invoice after it was received: the exchange difference, on the day it was applied (migration 955).
        SELECT ra.applied_on, GREATEST(ra.advance_paise - ra.allocated_paise, 0), GREATEST(ra.allocated_paise - ra.advance_paise, 0),
               upper(COALESCE(r.txn_currency, 'INR')), 0::bigint
          FROM public.receipt_allocations ra
          JOIN public.receipts r ON r.id = ra.receipt_id
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND NOT COALESCE(r.is_reversed, false)
           AND ra.applied_on IS NOT NULL AND ra.advance_paise <> ra.allocated_paise
           AND ra.applied_on < p_before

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
        -- A voucher of the old books that names this customer, on whichever side it moved them (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'customer'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.customer_id = p_party
           AND w.voucher_date < p_before

        UNION ALL
        -- A manual journal that names this customer, on whichever side it moved them (migration 983).
        SELECT je.entry_date, jl.debit_paise, jl.credit_paise, 'INR', jl.debit_paise + jl.credit_paise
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
        SELECT b.bill_date, 0::bigint, COALESCE(b.net_payable_paise, 0),
               upper(COALESCE(b.txn_currency, 'INR')),
               COALESCE(b.txn_net_payable, COALESCE(b.net_payable_paise, 0))
          FROM public.purchase_bills b
         WHERE p_kind = 'vendor'
           AND b.firm_id = p_firm AND b.client_id = p_client AND b.vendor_id = p_party
           AND b.deleted_at IS NULL
           AND COALESCE(b.status, '') NOT IN ('draft', 'cancelled')
           AND NOT b.is_opening          -- already in the seed, as above
           AND b.bill_date < p_before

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
        SELECT p.payment_date,
               COALESCE(p.amount_paise, 0)
             + COALESCE((SELECT SUM(COALESCE(a.base_delta_paise, 0))
                           FROM public.fx_adjustments a
                          WHERE a.firm_id = p_firm AND a.client_id = p_client
                            AND a.document_type = 'purchase_payment'
                            AND a.document_id = p.id), 0),
               0::bigint,
               upper(COALESCE(p.txn_currency, 'INR')),
               COALESCE(p.txn_amount,
                        COALESCE(p.amount_paise, 0)
                      + COALESCE((SELECT SUM(COALESCE(a.base_delta_paise, 0))
                                    FROM public.fx_adjustments a
                                   WHERE a.firm_id = p_firm AND a.client_id = p_client
                                     AND a.document_type = 'purchase_payment'
                                     AND a.document_id = p.id), 0))
          FROM public.purchase_payments p
         WHERE p_kind = 'vendor'
           AND p.firm_id = p_firm AND p.client_id = p_client AND p.vendor_id = p_party
           AND NOT COALESCE(p.is_reversed, false)
           AND p.payment_date < p_before

        UNION ALL
        -- An advance put against a bill after it was paid: the exchange difference, on the day it was applied (migration 955).
        SELECT pa.applied_on, GREATEST(pa.allocated_paise - pa.advance_paise, 0), GREATEST(pa.advance_paise - pa.allocated_paise, 0),
               upper(COALESCE(p.txn_currency, 'INR')), 0::bigint
          FROM public.purchase_payment_allocations pa
          JOIN public.purchase_payments p ON p.id = pa.purchase_payment_id
         WHERE p_kind = 'vendor'
           AND p.firm_id = p_firm AND p.client_id = p_client AND p.vendor_id = p_party
           AND NOT COALESCE(p.is_reversed, false)
           AND pa.applied_on IS NOT NULL AND pa.advance_paise <> pa.allocated_paise
           AND pa.applied_on < p_before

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
        -- A voucher of the old books that names this supplier (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'vendor'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.vendor_id = p_party
           AND w.voucher_date < p_before

        UNION ALL
        -- A manual journal that names this supplier, on whichever side it moved them (migration 983).
        SELECT je.entry_date, jl.debit_paise, jl.credit_paise, 'INR', jl.debit_paise + jl.credit_paise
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

CREATE OR REPLACE FUNCTION public.trade_payables_by_supplier_class(
    p_firm   uuid,
    p_client uuid,
    p_dates  date[]
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_catalog
AS $fn$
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
        SELECT a.purchase_bill_id AS bill_id, COALESCE(a.applied_on, p.payment_date) AS payment_date, p.is_reversed, p.reversed_on, a.allocated_paise AS off_paise
          FROM payments p
          JOIN public.purchase_payment_allocations a ON a.purchase_payment_id = p.id
         WHERE p.is_reversed OR NOT COALESCE(a.is_voided, false)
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
        SELECT a.purchase_bill_id, n.credit_note_date, -a.allocated_paise
          FROM public.purchase_credit_note_allocations a
          JOIN public.purchase_credit_notes n ON n.id = a.credit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT l.applied_to_id, (l.created_at AT TIME ZONE 'Asia/Kolkata')::date, -l.amount_paise
          FROM public.party_credit_ledger l
         WHERE l.firm_id = p_firm AND l.client_id = p_client
           AND l.kind = 'application' AND l.applied_to_type = 'purchase_bill'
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
$fn$;

CREATE OR REPLACE FUNCTION public.apply_foreign_advance_atomic(p_apply jsonb, p_journal_entry jsonb, p_journal_lines jsonb)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $fn$
DECLARE
  v_kind      text := p_apply->>'kind';                               -- 'payment', 'receipt', 'credit_note' or 'debit_note'
  v_on_a_bill boolean := COALESCE(p_apply->>'kind', '') IN ('payment', 'debit_note');
  v_a_note    boolean := COALESCE(p_apply->>'kind', '') IN ('credit_note', 'debit_note');
  v_firm      uuid := NULLIF(p_apply->>'firm_id', '')::uuid;
  v_client    uuid := NULLIF(p_apply->>'client_id', '')::uuid;
  v_paid_id   uuid := NULLIF(p_apply->>'paid_id', '')::uuid;
  v_on        date := NULLIF(p_apply->>'applied_on', '')::date;
  v_ccy       text := upper(COALESCE(NULLIF(btrim(p_apply->>'txn_currency'), ''), 'INR'));
  v_advance   record;
  v_applied   bigint;
  v_left_txn  bigint;
  v_txn       bigint;
  v_carried   bigint;
  v_booked    bigint;
  v_moved     bigint;
  v_entry     uuid;
  v_row       jsonb;
  v_doc       record;
  v_f         bigint;
  v_r         bigint;
  v_a         bigint;
  v_status    text;
  v_alloc     uuid;
  v_out       jsonb := '[]'::jsonb;
  v_reason    text;
BEGIN
  IF v_kind IS NULL OR v_kind NOT IN ('payment', 'receipt', 'credit_note', 'debit_note') THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: say whether a payment, a receipt, a credit note or a debit note is applied';
  END IF;
  IF v_on IS NULL THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: the day it is applied is missing';
  END IF;
  -- No signed-in caller holds EXECUTE (below); a grant restored by hand would meet this check first.
  PERFORM public.assert_caller_acts_for('apply_foreign_advance_atomic', v_firm, v_client, '[["accounting","write","Executive"]]'::jsonb);
  -- The server's own call names a client of its firm (the ledger functions' rule, migration 546).
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_apply->>'audit_actor', p_apply->>'created_by', v_firm);
  -- A closed year is asked for every application and not only one with an entry: what a bill had paid at that date moves with it.
  v_reason := public.period_closure_reason(v_firm, v_client, v_on);
  IF v_reason IS NOT NULL THEN
    RAISE EXCEPTION '%', v_reason;
  END IF;

  -- 1. The advance, locked first.
  IF v_kind = 'payment' THEN
    SELECT p.id, p.payment_no AS doc_no, p.vendor_id AS party, p.payment_date AS on_date, COALESCE(p.is_reversed, false) AS reversed,
           upper(COALESCE(p.txn_currency, 'INR')) AS ccy, COALESCE(p.txn_amount, 0) AS txn, COALESCE(p.unallocated_paise, 0) AS carried,
           p.purchase_bill_id AS named
      INTO v_advance FROM public.purchase_payments p
     WHERE p.id = v_paid_id AND p.firm_id = v_firm AND p.client_id = v_client FOR NO KEY UPDATE;
    SELECT COALESCE(sum(a.allocated_txn), 0) INTO v_applied FROM public.purchase_payment_allocations a
     WHERE a.purchase_payment_id = v_paid_id AND NOT COALESCE(a.is_voided, false);
  -- Migration 1006. What is left of a customer's credit note, or of a debit note on a supplier: it was issued for more than its own invoice
  -- or bill still owed, or against none. The note keeps both figures itself, and a note in rupees has one: its paise are its currency.
  ELSIF v_kind = 'credit_note' THEN
    SELECT n.id, n.credit_note_no AS doc_no, n.customer_id AS party, n.credit_note_date AS on_date,
           (n.status IS DISTINCT FROM 'issued' OR n.deleted_at IS NOT NULL) AS reversed, upper(COALESCE(n.txn_currency, 'INR')) AS ccy,
           CASE WHEN n.txn_currency = 'INR' THEN n.total_paise ELSE COALESCE(n.txn_total, 0) END AS txn,
           COALESCE(n.party_paise, n.total_paise) - n.applied_paise AS carried, NULL::uuid AS named,
           CASE WHEN n.txn_currency = 'INR' THEN n.applied_paise ELSE n.applied_txn END AS used
      INTO v_advance FROM public.credit_notes n
     WHERE n.id = v_paid_id AND n.firm_id = v_firm AND n.client_id = v_client FOR NO KEY UPDATE;
    v_applied := v_advance.used;
  ELSIF v_kind = 'debit_note' THEN
    SELECT n.id, n.debit_note_no AS doc_no, n.vendor_id AS party, n.debit_note_date AS on_date,
           (n.status IS DISTINCT FROM 'issued' OR n.deleted_at IS NOT NULL) AS reversed, upper(COALESCE(n.txn_currency, 'INR')) AS ccy,
           CASE WHEN n.txn_currency = 'INR' THEN n.total_paise ELSE COALESCE(n.txn_total, 0) END AS txn,
           COALESCE(n.party_paise, n.total_paise) - n.applied_paise AS carried, NULL::uuid AS named,
           CASE WHEN n.txn_currency = 'INR' THEN n.applied_paise ELSE n.applied_txn END AS used
      INTO v_advance FROM public.debit_notes n
     WHERE n.id = v_paid_id AND n.firm_id = v_firm AND n.client_id = v_client FOR NO KEY UPDATE;
    v_applied := v_advance.used;
  ELSE
    SELECT r.id, r.receipt_no AS doc_no, r.customer_id AS party, r.receipt_date AS on_date, COALESCE(r.is_reversed, false) AS reversed,
           upper(COALESCE(r.txn_currency, 'INR')) AS ccy, COALESCE(r.txn_amount, 0) AS txn, COALESCE(r.unallocated_paise, 0) AS carried,
           NULL::uuid AS named
      INTO v_advance FROM public.receipts r
     WHERE r.id = v_paid_id AND r.firm_id = v_firm AND r.client_id = v_client FOR NO KEY UPDATE;
    SELECT COALESCE(sum(a.allocated_txn), 0) INTO v_applied FROM public.receipt_allocations a
     WHERE a.receipt_id = v_paid_id AND NOT COALESCE(a.is_voided, false);
  END IF;
  IF v_advance.id IS NULL THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % is not part of this client''s books', v_kind, v_paid_id;
  END IF;
  IF v_advance.reversed THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % has been reversed, or was never issued', v_kind, v_advance.doc_no;
  END IF;
  IF v_advance.named IS NOT NULL OR (v_ccy = 'INR' AND NOT v_a_note) OR v_advance.ccy <> v_ccy THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % is not an advance in %', v_kind, v_advance.doc_no, v_ccy;
  END IF;
  IF v_on < v_advance.on_date THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % was made on % and cannot be applied on %', v_kind, v_advance.doc_no, v_advance.on_date, v_on;
  END IF;
  v_left_txn := v_advance.txn - v_applied;
  -- VP001 is `settle_payment_atomic`'s state for "what you read has moved: prepare it again" (migration 784), never 40001.
  IF v_left_txn IS DISTINCT FROM NULLIF(p_apply->>'expect_left_txn', '')::bigint
     OR v_advance.carried IS DISTINCT FROM NULLIF(p_apply->>'expect_unallocated_paise', '')::bigint THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % changed while this was being prepared', v_kind, v_advance.doc_no USING ERRCODE = 'VP001';
  END IF;

  SELECT COALESCE(sum((x->>'txn')::bigint), 0), COALESCE(sum((x->>'advance_paise')::bigint), 0), COALESCE(sum((x->>'booked_paise')::bigint), 0)
    INTO v_txn, v_carried, v_booked FROM jsonb_array_elements(COALESCE(p_apply->'allocations', '[]'::jsonb)) AS x;
  IF v_txn <= 0 OR v_txn > v_left_txn THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % of % is applied and % is left of it', v_txn, v_ccy, v_left_txn;
  END IF;
  -- the last of the foreign money takes the last of the rupees, and nothing takes more than is there
  IF v_carried > v_advance.carried OR (v_txn = v_left_txn AND v_carried <> v_advance.carried) THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: the advance is carried at % paise and % are applied', v_advance.carried, v_carried;
  END IF;

  -- 2. The exchange difference: one entry, and only where there is one. Gain (+) or loss (-) as the settlement functions sign it: a
  -- payable cleared for less than it was booked at is a gain, a receivable cleared for more than it was booked at is a gain.
  v_moved := CASE WHEN v_on_a_bill THEN v_booked - v_carried ELSE v_carried - v_booked END;
  IF v_ccy = 'INR' AND EXISTS (SELECT 1 FROM jsonb_array_elements(p_apply->'allocations') AS x
                                WHERE (x->>'advance_paise')::bigint IS DISTINCT FROM (x->>'txn')::bigint OR (x->>'booked_paise')::bigint IS DISTINCT FROM (x->>'txn')::bigint) THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: an amount in rupees is worth itself and has no exchange difference';
  END IF;
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(p_apply->'allocations') AS x WHERE (x->>'advance_paise')::bigint <> (x->>'booked_paise')::bigint) THEN
    IF p_journal_entry IS NULL OR jsonb_typeof(p_journal_entry) <> 'object' THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: the exchange difference has no entry';
    END IF;
    IF (p_journal_entry->>'firm_id')::uuid IS DISTINCT FROM v_firm OR (p_journal_entry->>'client_id')::uuid IS DISTINCT FROM v_client
       OR (p_journal_entry->>'entry_date')::date IS DISTINCT FROM v_on OR (p_journal_entry->>'source_id')::uuid IS DISTINCT FROM v_paid_id THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: the entry is not of this client, this day and this %', v_kind USING ERRCODE = '42501';
    END IF;
    v_entry := public.post_journal_atomic(p_journal_entry, p_journal_lines);
  END IF;

  -- 3. The documents, each once, locked in one order.
  FOR v_row IN SELECT x FROM jsonb_array_elements(p_apply->'allocations') AS x ORDER BY (x->>'document_id')::uuid LOOP
    v_f := (v_row->>'txn')::bigint; v_r := (v_row->>'booked_paise')::bigint; v_a := (v_row->>'advance_paise')::bigint;
    IF v_on_a_bill THEN
      SELECT b.id, b.bill_no AS doc_no, b.vendor_id AS party, b.bill_date AS on_date, b.status, upper(COALESCE(b.txn_currency, 'INR')) AS ccy,
             CASE WHEN COALESCE(b.txn_currency, 'INR') = 'INR' THEN COALESCE(b.outstanding_paise, 0) ELSE COALESCE(b.txn_outstanding, 0) END AS open_txn,
             COALESCE(b.outstanding_paise, 0) AS open_paise, COALESCE(b.paid_txn, 0) AS paid_txn, COALESCE(b.paid_paise, 0) AS paid,
             COALESCE(b.debited_paise, 0) AS lowered, COALESCE(b.net_payable_paise, 0) + COALESCE(b.credit_note_paise, 0) AS payable
        INTO v_doc FROM public.purchase_bills b
       WHERE b.id = (v_row->>'document_id')::uuid AND b.firm_id = v_firm AND b.client_id = v_client FOR NO KEY UPDATE;
    ELSE
      SELECT i.id, i.invoice_no AS doc_no, i.customer_id AS party, i.invoice_date AS on_date, i.status, upper(COALESCE(i.txn_currency, 'INR')) AS ccy,
             CASE WHEN COALESCE(i.txn_currency, 'INR') = 'INR' THEN COALESCE(i.outstanding_paise, 0) ELSE COALESCE(i.txn_outstanding, 0) END AS open_txn,
             COALESCE(i.outstanding_paise, 0) AS open_paise, COALESCE(i.paid_txn, 0) AS paid_txn, COALESCE(i.paid_paise, 0) AS paid,
             COALESCE(i.credited_paise, 0) AS lowered, COALESCE(i.total_paise, 0) + COALESCE(i.debit_note_paise, 0) AS payable
        INTO v_doc FROM public.client_sales_invoices i
       WHERE i.id = (v_row->>'document_id')::uuid AND i.firm_id = v_firm AND i.client_id = v_client FOR NO KEY UPDATE;
    END IF;
    IF v_doc.id IS NULL THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: document % is not part of this client''s books', v_row->>'document_id';
    END IF;
    IF v_doc.party IS DISTINCT FROM v_advance.party THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % belongs to another party', v_doc.doc_no;
    END IF;
    IF v_doc.status IN ('draft', 'cancelled') OR v_doc.ccy <> v_ccy OR v_on < v_doc.on_date THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % (%, %, %) cannot take this advance on %', v_doc.doc_no, v_doc.status, v_doc.ccy, v_doc.on_date, v_on;
    END IF;
    IF v_doc.paid IS DISTINCT FROM NULLIF(v_row->>'expect_paid_paise', '')::bigint
       OR v_doc.paid_txn IS DISTINCT FROM NULLIF(v_row->>'expect_paid_txn', '')::bigint
       OR v_doc.lowered IS DISTINCT FROM NULLIF(v_row->>'expect_lowered_paise', '')::bigint
       -- migration 1006: what is open in both amounts, which a note of either kind moves
       OR (NULLIF(v_row->>'expect_open_txn', '') IS NOT NULL AND v_doc.open_txn <> (v_row->>'expect_open_txn')::bigint)
       OR (NULLIF(v_row->>'expect_open_paise', '') IS NOT NULL AND v_doc.open_paise <> (v_row->>'expect_open_paise')::bigint) THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % changed while this was being prepared', v_doc.doc_no USING ERRCODE = 'VP001';
    END IF;
    IF v_f <= 0 OR v_r < 0 OR v_a < 0 OR v_f > v_doc.open_txn OR v_doc.paid + v_r + v_doc.lowered > v_doc.payable THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % is more than % has left', v_f, v_doc.doc_no;
    END IF;
    v_status := CASE WHEN v_f >= v_doc.open_txn THEN 'paid' ELSE 'partially_paid' END;
    IF v_on_a_bill THEN
      UPDATE public.purchase_bills SET paid_paise = v_doc.paid + v_r, paid_txn = v_doc.paid_txn + CASE WHEN v_ccy = 'INR' THEN 0 ELSE v_f END,
             status = v_status, updated_at = now() WHERE id = v_doc.id;
    ELSE
      UPDATE public.client_sales_invoices SET paid_paise = v_doc.paid + v_r, paid_txn = v_doc.paid_txn + CASE WHEN v_ccy = 'INR' THEN 0 ELSE v_f END,
             status = v_status, updated_at = now() WHERE id = v_doc.id;
    END IF;
    IF v_kind = 'payment' THEN
      INSERT INTO public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_paid_id, v_doc.id, v_r, v_f, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    ELSIF v_kind = 'receipt' THEN
      INSERT INTO public.receipt_allocations (receipt_id, sales_invoice_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_paid_id, v_doc.id, v_r, v_f, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    ELSIF v_kind = 'credit_note' THEN
      INSERT INTO public.credit_note_allocations (firm_id, credit_note_id, sales_invoice_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_firm, v_paid_id, v_doc.id, v_r, CASE WHEN v_ccy = 'INR' THEN NULL ELSE v_f END, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    ELSE
      INSERT INTO public.debit_note_allocations (firm_id, debit_note_id, purchase_bill_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_firm, v_paid_id, v_doc.id, v_r, CASE WHEN v_ccy = 'INR' THEN NULL ELSE v_f END, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    END IF;
    IF v_a <> v_r THEN
      INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate,
                                         base_delta_paise, journal_entry_id, rate_source, created_by)
      VALUES (v_firm, v_client, 'realized', CASE v_kind WHEN 'payment' THEN 'purchase_payment_allocation' WHEN 'receipt' THEN 'receipt_allocation'
                                                WHEN 'credit_note' THEN 'credit_note_allocation' ELSE 'debit_note_allocation' END, v_alloc,
              v_ccy, NULLIF(v_row->>'document_rate', '')::numeric, NULLIF(p_apply->>'settlement_rate', '')::numeric,
              CASE WHEN v_on_a_bill THEN v_r - v_a ELSE v_a - v_r END, v_entry, CASE WHEN v_a_note THEN 'note' ELSE 'advance' END,
              NULLIF(p_apply->>'created_by', '')::uuid);
    END IF;
    v_out := v_out || jsonb_build_object('allocation_id', v_alloc, 'document_id', v_doc.id, 'document_no', v_doc.doc_no, 'txn', v_f,
                                         'booked_paise', v_r, 'advance_paise', v_a, 'new_status', v_status);
  END LOOP;

  -- 4. What is left of the advance.
  IF v_kind = 'payment' THEN
    UPDATE public.purchase_payments SET unallocated_paise = v_advance.carried - v_carried, updated_at = now() WHERE id = v_paid_id;
  ELSIF v_kind = 'receipt' THEN
    UPDATE public.receipts SET unallocated_paise = v_advance.carried - v_carried, updated_at = now() WHERE id = v_paid_id;
  ELSIF v_kind = 'credit_note' THEN
    UPDATE public.credit_notes SET applied_paise = applied_paise + v_carried, applied_txn = applied_txn + CASE WHEN v_ccy = 'INR' THEN 0 ELSE v_txn END WHERE id = v_paid_id;
  ELSE
    UPDATE public.debit_notes SET applied_paise = applied_paise + v_carried, applied_txn = applied_txn + CASE WHEN v_ccy = 'INR' THEN 0 ELSE v_txn END WHERE id = v_paid_id;
  END IF;
  RETURN jsonb_build_object('allocations', v_out, 'journal_entry_id', v_entry, 'realized_fx_paise', v_moved,
                            'left_txn', v_left_txn - v_txn, 'unallocated_paise', v_advance.carried - v_carried);
END
$fn$;

DROP POLICY IF EXISTS party_credit_balances_read_tier ON public.party_credit_balances;
DROP FUNCTION IF EXISTS public.take_back_application_atomic(jsonb, jsonb, jsonb);
DROP FUNCTION IF EXISTS public.reverse_party_refund_atomic(jsonb, jsonb, jsonb);
DROP FUNCTION IF EXISTS public.refund_party_credit_atomic(jsonb, jsonb, jsonb);
DROP FUNCTION IF EXISTS public.move_a_partys_credit(text, uuid, text, bigint, bigint, boolean);
DROP FUNCTION IF EXISTS public.lock_a_partys_credit(text, uuid, uuid, uuid);
DROP TABLE IF EXISTS public.party_refund_lines;
DROP TABLE IF EXISTS public.party_refunds;
ALTER TABLE public.receipt_allocations DROP COLUMN IF EXISTS take_back_entry_id, DROP COLUMN IF EXISTS taken_back_on;
ALTER TABLE public.purchase_payment_allocations DROP COLUMN IF EXISTS take_back_entry_id, DROP COLUMN IF EXISTS taken_back_on;
ALTER TABLE public.credit_note_allocations DROP COLUMN IF EXISTS take_back_entry_id, DROP COLUMN IF EXISTS taken_back_on;
ALTER TABLE public.debit_note_allocations DROP COLUMN IF EXISTS take_back_entry_id, DROP COLUMN IF EXISTS taken_back_on;
ALTER TABLE public.receipts DROP CONSTRAINT IF EXISTS receipts_refunded_is_not_negative, DROP COLUMN IF EXISTS refunded_paise, DROP COLUMN IF EXISTS refunded_txn;
ALTER TABLE public.purchase_payments DROP CONSTRAINT IF EXISTS purchase_payments_refunded_is_not_negative, DROP COLUMN IF EXISTS refunded_paise, DROP COLUMN IF EXISTS refunded_txn;

COMMIT;
