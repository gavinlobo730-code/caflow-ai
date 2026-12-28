-- Migration 944: a voucher of the books a client came from is posted as it stood, and names the customers and suppliers it moved (POST-C-154).
--
-- WHAT WAS MISSING
--   A client brought over from Tally had what it stood at when the books began and nothing after it. The vouchers were read, counted and thrown away.
--   Posting them as plain journal entries alone would have left every customer's statement wrong: an entry says "Trade Receivables" and not who.
--
-- WHAT THIS DOES
--   `carried_over_vouchers`: one row a voucher brought in, with the number, type and date it had there, and the entry it posted. The entry is the
--   record a CA opens (`journal_entries.source_type` 'carried_over_voucher', with no document beside it). It is NOT an invoice, a bill or a note, and no
--   return reads it: what it declared was declared from the old books.
--   `carried_over_voucher_parties`: each line of it that moved a customer or a supplier, with who, how much and which bills it set off.
--   `carry_over_vouchers`: posts a batch through `post_journal_atomic`, one voucher at a time, each whole or not at all, and marks the import's item with
--   it in the same step, so a run that stops can be run again and nothing is posted twice. A voucher is known by its own id in the old books.
--   `take_back_carried_over_vouchers`: undoes them. The whole entry with its lines goes to the edit log first, as with a manual entry (migration 276);
--   one something names since is kept and answered with what. A closed year refuses the call and nothing changes.
--   `party_opening_position` (last defined by 937) and `party_ledger_as_at` (419) read the parties; `voucher_series_of` (863) gives these no number of
--   our own series. Each body is its last definition with only that.
--   `tally_migration_jobs.voucher_types`: the voucher types the file defines and Tally's own type each is under, so that a day book read later knows what
--   the firm's own "Tax Invoice" is.
--
-- WHO MAY TOUCH IT: the API alone, naming the firm and the client it has asserted. Nobody signed in holds a privilege on either table or runs either
-- function, and `party_ledger_as_at`, which reads one of them as its caller, is the server's too from now on.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.carried_over_vouchers (
    id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id           UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
    client_id         UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    job_id            UUID        REFERENCES public.tally_migration_jobs(id) ON DELETE SET NULL,
    source_key        TEXT        NOT NULL,
    voucher_type      TEXT        NOT NULL,
    base_type         TEXT        NOT NULL,
    voucher_number    TEXT,
    voucher_date      DATE        NOT NULL,
    reference         TEXT,
    narration         TEXT,
    total_paise       BIGINT      NOT NULL,
    fingerprint       TEXT        NOT NULL,
    journal_entry_id  UUID        NOT NULL REFERENCES public.journal_entries(id) ON DELETE CASCADE,
    created_by        UUID        REFERENCES public.users(id) ON DELETE SET NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT carried_over_vouchers_source_key_check CHECK (btrim(source_key) <> ''),
    CONSTRAINT carried_over_vouchers_total_check CHECK (total_paise > 0),
    CONSTRAINT carried_over_vouchers_base_type_check
        CHECK (base_type IN ('Contra', 'Credit Note', 'Debit Note', 'Journal', 'Payment', 'Payroll', 'Purchase', 'Receipt', 'Sales')),
    CONSTRAINT carried_over_vouchers_once_a_client UNIQUE (client_id, source_key)
);
CREATE INDEX IF NOT EXISTS carried_over_vouchers_client_date_idx ON public.carried_over_vouchers (client_id, voucher_date);
CREATE UNIQUE INDEX IF NOT EXISTS carried_over_vouchers_entry_idx ON public.carried_over_vouchers (journal_entry_id);

CREATE TABLE IF NOT EXISTS public.carried_over_voucher_parties (
    id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
    client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    voucher_id    UUID        NOT NULL REFERENCES public.carried_over_vouchers(id) ON DELETE CASCADE,
    line_order    INTEGER     NOT NULL,
    customer_id   UUID        REFERENCES public.customers(id),
    vendor_id     UUID        REFERENCES public.vendors(id),
    voucher_date  DATE        NOT NULL,
    debit_paise   BIGINT      NOT NULL DEFAULT 0,
    credit_paise  BIGINT      NOT NULL DEFAULT 0,
    bills         JSONB,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT carried_over_voucher_parties_one_party_check CHECK (num_nonnulls(customer_id, vendor_id) = 1),
    CONSTRAINT carried_over_voucher_parties_one_side_check
        CHECK (debit_paise >= 0 AND credit_paise >= 0 AND (debit_paise > 0) <> (credit_paise > 0)),
    CONSTRAINT carried_over_voucher_parties_bills_check CHECK (bills IS NULL OR jsonb_typeof(bills) = 'array'),
    CONSTRAINT carried_over_voucher_parties_once_a_line UNIQUE (voucher_id, line_order)
);
CREATE INDEX IF NOT EXISTS carried_over_voucher_parties_customer_idx ON public.carried_over_voucher_parties (customer_id, voucher_date) WHERE customer_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS carried_over_voucher_parties_vendor_idx ON public.carried_over_voucher_parties (vendor_id, voucher_date) WHERE vendor_id IS NOT NULL;

COMMENT ON TABLE public.carried_over_vouchers IS
    'POST-C-154, migration 944. A voucher of the books a client came from, posted as it stood there. No return reads it. Written by the API only.';
COMMENT ON COLUMN public.carried_over_vouchers.source_key IS 'What the old books know the voucher by: Tally''s own id, the same in every export of it.';
COMMENT ON COLUMN public.carried_over_vouchers.fingerprint IS
    'A digest of its date and lines as the file gave them, so a voucher changed there since is told from one that is only in the file again.';
COMMENT ON TABLE public.carried_over_voucher_parties IS
    'POST-C-154, migration 944. Each line of a carried-over voucher that moved a customer or a supplier. Written by the API only.';

ALTER TABLE public.tally_migration_jobs ADD COLUMN IF NOT EXISTS voucher_types JSONB;
COMMENT ON COLUMN public.tally_migration_jobs.voucher_types IS
    'The voucher types the export defines, each with the type of Tally''s own it is under (migration 944). NULL: the file defines none.';

-- The database refuses a row whose client, party, entry or editor is another's.
SELECT public.guard_client_firm('public.carried_over_vouchers');
SELECT public.guard_member_firm('public.carried_over_vouchers');
SELECT public.guard_journal_entry('public.carried_over_vouchers', 'journal_entry_id');
SELECT public.guard_client_firm('public.carried_over_voucher_parties');

-- No audit trigger on either: the entry and each of its lines are on the edit log as they are posted, and the taking back writes the whole of it there.
ALTER TABLE public.carried_over_vouchers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.carried_over_voucher_parties ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.carried_over_vouchers, public.carried_over_voucher_parties FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.carried_over_vouchers, public.carried_over_voucher_parties TO service_role;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['carried_over_vouchers', 'carried_over_voucher_parties'] LOOP
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_firm_isolation', t);
    EXECUTE format('CREATE POLICY %I ON public.%I FOR ALL TO authenticated '
                   'USING (firm_id = (SELECT public.get_my_firm_id())) WITH CHECK (firm_id = (SELECT public.get_my_firm_id()))',
                   t || '_firm_isolation', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_assignment_scope', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))',
                   t || '_assignment_scope', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_internal_partner_only', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text) '
                   'WITH CHECK ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)',
                   t || '_internal_partner_only', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_insert', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_insert', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_update', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR UPDATE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_update', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_delete', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR DELETE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_delete', t);
    END LOOP;
END $$;

-- ── the readers ─────────────────────────────────────────────────────────────────────────────────────────────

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
                                               'purchase_bill', 'debit_note', 'purchase_credit_note',
                                               -- a voucher of the books the client came from keeps the number it had there (migration 944)
                                               'carried_over_voucher');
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

        UNION ALL
        -- A voucher of the old books that names this customer, on whichever side it moved them (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'customer'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.customer_id = p_party
           AND w.voucher_date < p_before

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

        UNION ALL
        -- A voucher of the old books that names this supplier (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'vendor'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.vendor_id = p_party
           AND w.voucher_date < p_before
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
             je.id AS entry_id,
             jl.line_order,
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

REVOKE ALL ON FUNCTION public.party_ledger_as_at(uuid, uuid, uuid, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.party_ledger_as_at(uuid, uuid, uuid, date) TO service_role;

-- ── bringing them in ────────────────────────────────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION public.carry_over_vouchers(p_firm uuid, p_client uuid, p_job uuid, p_vouchers jsonb)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
    v        jsonb;
    v_doc    jsonb;
    v_id     uuid;
    v_entry  uuid;
    v_held   public.carried_over_vouchers;
    v_state  text;
    v_said   text;
    v_code   text;
    v_out    jsonb := '[]'::jsonb;
BEGIN
    IF auth.uid() IS NOT NULL THEN
        RAISE EXCEPTION 'carry_over_vouchers: only the server brings vouchers in' USING ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = p_client AND c.firm_id = p_firm) THEN
        RAISE EXCEPTION 'carry_over_vouchers: client % is not a client of firm %', p_client, p_firm USING ERRCODE = '42501';
    END IF;

    FOR v IN SELECT value FROM jsonb_array_elements(p_vouchers) LOOP
        v_doc := v->'voucher'; v_id := NULL; v_said := NULL; v_code := NULL; v_held := NULL;
        IF (v->'entry'->>'firm_id')::uuid IS DISTINCT FROM p_firm OR (v->'entry'->>'client_id')::uuid IS DISTINCT FROM p_client THEN
            RAISE EXCEPTION 'carry_over_vouchers: an entry names another client' USING ERRCODE = '42501';
        END IF;
        BEGIN
            SELECT * INTO v_held FROM public.carried_over_vouchers
             WHERE client_id = p_client AND firm_id = p_firm AND source_key = v_doc->>'source_key';
            IF v_held.id IS NOT NULL THEN
                v_state := CASE WHEN v_held.fingerprint = v_doc->>'fingerprint' THEN 'already' ELSE 'differs' END;
            ELSIF EXISTS (SELECT 1 FROM public.journal_entries je
                           WHERE je.firm_id = p_firm AND je.client_id = p_client AND je.reference_no = v->'entry'->>'reference_no'
                             AND je.entry_date = (v->'entry'->>'entry_date')::date AND je.deleted_at IS NULL) THEN
                -- The ledger's own writer would answer with that entry's id, and this voucher would then name somebody else's entry.
                v_state := 'number_taken';
            ELSE
                v_id := gen_random_uuid();
                v_entry := public.post_journal_atomic((v->'entry') || jsonb_build_object('source_type', 'carried_over_voucher'), v->'lines');
                INSERT INTO public.carried_over_vouchers (id, firm_id, client_id, job_id, source_key, voucher_type, base_type, voucher_number,
                                                          voucher_date, reference, narration, total_paise, fingerprint, journal_entry_id, created_by)
                VALUES (v_id, p_firm, p_client, p_job, v_doc->>'source_key', v_doc->>'voucher_type', v_doc->>'base_type',
                        NULLIF(v_doc->>'voucher_number', ''), (v_doc->>'voucher_date')::date, NULLIF(v_doc->>'reference', ''),
                        NULLIF(v_doc->>'narration', ''), (v_doc->>'total_paise')::bigint, v_doc->>'fingerprint', v_entry, NULLIF(v->'entry'->>'created_by', '')::uuid);
                INSERT INTO public.carried_over_voucher_parties (firm_id, client_id, voucher_id, line_order, customer_id, vendor_id, voucher_date,
                                                                 debit_paise, credit_paise, bills)
                SELECT p_firm, p_client, v_id, (w->>'line_order')::int, NULLIF(w->>'customer_id', '')::uuid, NULLIF(w->>'vendor_id', '')::uuid,
                       (v_doc->>'voucher_date')::date, l.debit_paise, l.credit_paise, NULLIF(w->'bills', 'null'::jsonb)
                  FROM jsonb_array_elements(COALESCE(v->'parties', '[]'::jsonb)) w
                  -- The amounts are the posted line's own, so what a statement says and what the ledger says cannot be two figures.
                  JOIN public.journal_lines l ON l.journal_entry_id = v_entry AND l.line_order = (w->>'line_order')::int;
                v_state := 'posted';
            END IF;
            IF v_state IN ('posted', 'already') AND NULLIF(v->>'item_id', '') IS NOT NULL THEN
                UPDATE public.tally_migration_items
                   SET status = 'imported', created_record_id = v_id, error_message = NULL,
                       created_record_type = CASE WHEN v_id IS NULL THEN NULL ELSE 'carried_over_vouchers' END
                 WHERE id = (v->>'item_id')::uuid AND job_id = p_job AND firm_id = p_firm;
            END IF;
        EXCEPTION WHEN OTHERS THEN
            -- This voucher alone is undone; what the database said of it is the answer, and the rest go on.
            v_state := 'refused'; v_said := SQLERRM; v_code := SQLSTATE; v_id := NULL;
        END;
        v_out := v_out || jsonb_build_object('item_id', v->>'item_id', 'state', v_state, 'id', v_id, 'said', v_said, 'code', v_code,
                                             'held_paise', v_held.total_paise, 'held_date', v_held.voucher_date);
    END LOOP;
    RETURN v_out;
END;
$function$;

COMMENT ON FUNCTION public.carry_over_vouchers(uuid, uuid, uuid, jsonb) IS
    'POST-C-154, migration 944. Posts vouchers of the old books, each whole or not at all, and answers what became of each: posted, already, differs, '
    'number_taken or refused. The server alone.';

-- ── taking them back ────────────────────────────────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION public.take_back_carried_over_vouchers(p_firm uuid, p_client uuid, p_actor uuid, p_voucher_ids uuid[])
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
    v_reason text;
    v_auth   uuid;
    v_email  text;
    v_kept   jsonb;
    v_gone   uuid[];
    v_ids    uuid[];
BEGIN
    IF auth.uid() IS NOT NULL THEN
        RAISE EXCEPTION 'take_back_carried_over_vouchers: only the server takes vouchers back' USING ERRCODE = '42501';
    END IF;

    PERFORM 1 FROM public.carried_over_vouchers w
      JOIN public.journal_entries je ON je.id = w.journal_entry_id
     WHERE w.id = ANY (p_voucher_ids) AND w.firm_id = p_firm AND w.client_id = p_client
       FOR UPDATE OF w, je;

    -- A year somebody closed keeps what is in it. Asked of every day first, so a refusal finds nothing changed.
    SELECT said.reason INTO v_reason
      FROM (SELECT DISTINCT w.voucher_date FROM public.carried_over_vouchers w
             WHERE w.id = ANY (p_voucher_ids) AND w.firm_id = p_firm AND w.client_id = p_client) d
      CROSS JOIN LATERAL (SELECT public.period_closure_reason(p_firm, p_client, d.voucher_date) AS reason) said
     WHERE said.reason IS NOT NULL ORDER BY d.voucher_date LIMIT 1;
    IF v_reason IS NOT NULL THEN
        RAISE EXCEPTION '%', v_reason;
    END IF;

    WITH mine AS (
        SELECT w.id, w.journal_entry_id AS entry FROM public.carried_over_vouchers w
         WHERE w.id = ANY (p_voucher_ids) AND w.firm_id = p_firm AND w.client_id = p_client
    ), uses AS (
        -- Everything outside the ledger that can name an entry; the test of this migration holds the list to the catalogue.
        SELECT m.id, 'reversal' AS named_by FROM mine m JOIN public.journal_entries x ON x.reversal_of = m.entry AND x.deleted_at IS NULL
        UNION SELECT m.id, 'bank_line' FROM mine m JOIN public.bank_transactions x ON m.entry IN (x.reconciled_journal_id, x.posted_journal_id)
        UNION SELECT m.id, 'bank_line' FROM mine m JOIN public.journal_lines l ON l.journal_entry_id = m.entry
                                        JOIN public.bank_reconciliation_matches x ON x.journal_line_id = l.id
        UNION SELECT m.id, 'tds_challan' FROM mine m JOIN public.tds_challans x ON x.journal_entry_id = m.entry
        UNION SELECT m.id, 'remittance' FROM mine m JOIN public.statutory_remittances x ON x.journal_entry_id = m.entry
        UNION SELECT m.id, 'disallowance' FROM mine m JOIN public.tax_disallowances x ON x.journal_entry_id = m.entry
        UNION SELECT m.id, 'itc_reversal' FROM mine m JOIN public.itc_reversal_register x ON x.journal_entry_id = m.entry
        UNION SELECT m.id, 'suggestion' FROM mine m JOIN public.auto_journal_suggestions x ON x.journal_entry_id = m.entry
    )
    SELECT COALESCE(jsonb_object_agg(u.id::text, u.names), '{}'::jsonb) INTO v_kept
      FROM (SELECT id, jsonb_agg(DISTINCT named_by) AS names FROM uses GROUP BY id) u;

    SELECT COALESCE(array_agg(w.id), '{}'), COALESCE(array_agg(w.journal_entry_id), '{}') INTO v_gone, v_ids
      FROM public.carried_over_vouchers w
     WHERE w.id = ANY (p_voucher_ids) AND w.firm_id = p_firm AND w.client_id = p_client AND NOT v_kept ? w.id::text;

    IF cardinality(v_gone) > 0 THEN
        SELECT u.auth_user_id, u.email INTO v_auth, v_email FROM public.users u WHERE u.id = p_actor AND u.firm_id = p_firm;
        -- The record before the deletion, and not swallowed: if it cannot be written the entries stay.
        INSERT INTO public.audit_log (firm_id, actor_id, actor_email, entity_type, entity_id, action, old_data, new_data, metadata)
        SELECT p_firm, v_auth, v_email, 'journal_entry', w.journal_entry_id::text, 'delete',
               public.journal_entry_snapshot(p_firm, p_client, w.journal_entry_id), NULL,
               jsonb_build_object('source', 'take_back_carried_over_vouchers', 'migration', 944, 'soft_delete', true, 'client_id', p_client,
                                  'voucher', to_jsonb(w))
          FROM public.carried_over_vouchers w WHERE w.id = ANY (v_gone);

        PERFORM set_config('app.journal_edit', 'on', true);
        UPDATE public.journal_entries SET deleted_at = now(), updated_at = now() WHERE id = ANY (v_ids) AND firm_id = p_firm;
        PERFORM set_config('app.journal_edit', '', true);
        DELETE FROM public.carried_over_vouchers WHERE id = ANY (v_gone) AND firm_id = p_firm;
        PERFORM public.apb_rebuild_client(p_firm, p_client);
    END IF;

    RETURN jsonb_build_object('gone', to_jsonb(v_gone), 'kept', v_kept);
END;
$function$;

COMMENT ON FUNCTION public.take_back_carried_over_vouchers(uuid, uuid, uuid, uuid[]) IS
    'POST-C-154, migration 944. Undoes carried-over vouchers: which are gone, and which were kept with what names each. The server alone.';

REVOKE ALL ON FUNCTION public.carry_over_vouchers(uuid, uuid, uuid, jsonb) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.take_back_carried_over_vouchers(uuid, uuid, uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.carry_over_vouchers(uuid, uuid, uuid, jsonb) TO service_role;
GRANT EXECUTE ON FUNCTION public.take_back_carried_over_vouchers(uuid, uuid, uuid, uuid[]) TO service_role;

COMMIT;
