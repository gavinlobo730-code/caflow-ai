-- Rollback of migration 944. It refuses while a voucher of old books is in anybody's ledger: undo those imports in the Migration Center first, or their
-- entries would stay with nothing saying whose they are. The three functions go back to what 863, 937 and 419 made them.
BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.carried_over_vouchers) THEN
        RAISE EXCEPTION 'Vouchers of old books are in the ledger. Undo those imports before taking this migration back.';
    END IF;
END $$;

DROP FUNCTION IF EXISTS public.carry_over_vouchers(uuid, uuid, uuid, jsonb);
DROP FUNCTION IF EXISTS public.take_back_carried_over_vouchers(uuid, uuid, uuid, uuid[]);

CREATE OR REPLACE FUNCTION public.voucher_series_of(p_entry_type text, p_source_type text, p_entry_date date)
RETURNS text
LANGUAGE sql
IMMUTABLE
SET search_path = public, pg_temp
AS $$
    SELECT kind.prefix || '/' || lpad((fy.starts % 100)::text, 2, '0') || '-' || lpad(((fy.starts + 1) % 100)::text, 2, '0')
      -- A sale or a purchase typed by hand has no document behind it: it is a journal, like the rest.
      FROM (SELECT CASE p_entry_type WHEN 'Payment' THEN 'PV' WHEN 'Receipt' THEN 'RV' WHEN 'Contra' THEN 'CV'
                                     WHEN 'Opening' THEN NULL ELSE 'JV' END AS prefix) kind,
           -- The financial year runs from 1 April.
           (SELECT extract(year FROM p_entry_date)::int - (extract(month FROM p_entry_date) < 4)::int AS starts) fy
     WHERE kind.prefix IS NOT NULL
       AND COALESCE(p_source_type, '') NOT IN ('sales_invoice', 'credit_note', 'sales_debit_note',
                                               'purchase_bill', 'debit_note', 'purchase_credit_note');
$$;

CREATE OR REPLACE FUNCTION public.party_opening_position(
    p_firm   uuid,
    p_client uuid,
    p_party  uuid,
    p_kind   text,            -- 'customer' (receivable) | 'vendor' (payable)
    p_before date             -- events STRICTLY before this date
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = public, pg_catalog
AS $fn$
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
        SELECT d.debit_note_date, COALESCE(d.total_paise, 0), 0::bigint,
               'INR', COALESCE(d.total_paise, 0)
          FROM public.sales_debit_notes d
         WHERE p_kind = 'customer'
           AND d.firm_id = p_firm AND d.client_id = p_client AND d.customer_id = p_party
           AND d.deleted_at IS NULL
           AND COALESCE(d.status, '') NOT IN ('draft', 'cancelled')
           AND d.debit_note_date < p_before

        UNION ALL
        -- Credit note: CREDIT.
        SELECT n.credit_note_date, 0::bigint, COALESCE(n.total_paise, 0),
               'INR', COALESCE(n.total_paise, 0)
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
        SELECT r.receipt_date, 0::bigint,
               COALESCE((SELECT SUM(COALESCE(ra.allocated_paise, 0))
                           FROM public.receipt_allocations ra
                          WHERE ra.receipt_id = r.id), 0)
             + COALESCE(r.unallocated_paise, 0),
               upper(COALESCE(r.txn_currency, 'INR')),
               COALESCE(r.txn_amount,
                        COALESCE((SELECT SUM(COALESCE(ra.allocated_paise, 0))
                                    FROM public.receipt_allocations ra
                                   WHERE ra.receipt_id = r.id), 0)
                      + COALESCE(r.unallocated_paise, 0))
          FROM public.receipts r
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND NOT COALESCE(r.is_reversed, false)
           AND r.receipt_date < p_before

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
        SELECT pn.credit_note_date, 0::bigint, COALESCE(pn.total_paise, 0),
               'INR', COALESCE(pn.total_paise, 0)
          FROM public.purchase_credit_notes pn
         WHERE p_kind = 'vendor'
           AND pn.firm_id = p_firm AND pn.client_id = p_client AND pn.vendor_id = p_party
           AND pn.deleted_at IS NULL
           AND COALESCE(pn.status, '') NOT IN ('draft', 'cancelled')
           AND pn.credit_note_date < p_before

        UNION ALL
        -- Debit note raised on the vendor: DEBIT (reduces the payable).
        SELECT vd.debit_note_date, COALESCE(vd.total_paise, 0), 0::bigint,
               'INR', COALESCE(vd.total_paise, 0)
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
$fn$;

CREATE OR REPLACE FUNCTION public.party_ledger_as_at(
    p_firm    uuid,
    p_client  uuid,
    p_account uuid,
    p_as_of   date
) RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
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
             END AS customer_id,
             CASE l.source_type
                 WHEN 'purchase_bill'        THEN (SELECT vendor_id FROM public.purchase_bills        WHERE id = l.source_id)
                 WHEN 'debit_note'           THEN (SELECT vendor_id FROM public.debit_notes           WHERE id = l.source_id)
                 WHEN 'purchase_credit_note' THEN (SELECT vendor_id FROM public.purchase_credit_notes WHERE id = l.source_id)
                 WHEN 'purchase_payment'     THEN (SELECT vendor_id FROM public.purchase_payments     WHERE id = l.source_id)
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

GRANT EXECUTE ON FUNCTION public.party_ledger_as_at(uuid, uuid, uuid, date) TO authenticated, service_role;

DROP TABLE IF EXISTS public.carried_over_voucher_parties;
DROP TABLE IF EXISTS public.carried_over_vouchers;
ALTER TABLE public.tally_migration_jobs DROP COLUMN IF EXISTS voucher_types;

COMMIT;
