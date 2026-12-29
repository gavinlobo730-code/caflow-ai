-- 983_a_manual_journal_names_the_party_and_the_document_it_settles.sql
--
-- WHAT IS WRONG
--     A journal typed by hand against Trade Receivables or Trade Payables (a bad debt written off, a customer set off against the same person as a supplier, a
--     rounding cleared) names nobody. The party's statement does not show it, the invoice it settles stays open and is aged and chased, and the control
--     account's breakdown can only say "manual". Every other entry has a document that names its party.
--
-- WHAT THIS DOES
--   1. journal_lines.customer_id / vendor_id: whom the line moves. settles_invoice_id / settles_bill_id: the document it settles, or NULL for an amount on
--      account. Only a manual journal and its reversal may carry them; the check that each line's account is this client's (migrations 360 and 418) asks
--      whose the party and the document are too.
--   2. post_journal_atomic and edit_posted_journal write them. Their bodies are the ones in force, with those columns added.
--   3. A live line (its entry posted and not deleted) that names a document settles it: paid_paise, and the status that follows, move in the same
--      transaction as the entry. Posting a draft, correcting, deleting and reversing an entry each move them back or forward by the same rule, asked of the
--      whole statement at once, so an entry and its reversal deleted together change nothing. A document is never settled beyond what is open on it, and a
--      document billed in a foreign currency is not settled in rupees.
--   4. party_ledger_as_at puts a named line under its party, and party_opening_position counts it.
--
-- Nothing stored changes: every line there is names nobody.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.journal_lines
  ADD COLUMN IF NOT EXISTS customer_id        UUID REFERENCES public.customers(id),
  ADD COLUMN IF NOT EXISTS vendor_id          UUID REFERENCES public.vendors(id),
  ADD COLUMN IF NOT EXISTS settles_invoice_id UUID REFERENCES public.client_sales_invoices(id),
  ADD COLUMN IF NOT EXISTS settles_bill_id    UUID REFERENCES public.purchase_bills(id);

ALTER TABLE public.journal_lines DROP CONSTRAINT IF EXISTS journal_lines_names_one_party;
ALTER TABLE public.journal_lines ADD CONSTRAINT journal_lines_names_one_party CHECK (
  num_nonnulls(customer_id, vendor_id) <= 1
  AND (settles_invoice_id IS NULL OR customer_id IS NOT NULL)
  AND (settles_bill_id IS NULL OR vendor_id IS NOT NULL));

CREATE INDEX IF NOT EXISTS journal_lines_customer_idx ON public.journal_lines (customer_id) WHERE customer_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS journal_lines_vendor_idx ON public.journal_lines (vendor_id) WHERE vendor_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS journal_lines_settles_invoice_idx ON public.journal_lines (settles_invoice_id) WHERE settles_invoice_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS journal_lines_settles_bill_idx ON public.journal_lines (settles_bill_id) WHERE settles_bill_id IS NOT NULL;

COMMENT ON COLUMN public.journal_lines.customer_id IS 'Migration 983: the customer a line of a manual journal moves. NULL everywhere else, where the entry''s own document names the party.';
COMMENT ON COLUMN public.journal_lines.vendor_id IS 'Migration 983: the supplier a line of a manual journal moves.';
COMMENT ON COLUMN public.journal_lines.settles_invoice_id IS 'Migration 983: the sales invoice this line settles. NULL: an amount on the customer''s account.';
COMMENT ON COLUMN public.journal_lines.settles_bill_id IS 'Migration 983: the purchase bill this line settles. NULL: an amount on the supplier''s account.';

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
             WHEN je.source_type IS DISTINCT FROM 'manual' THEN 'only a manual journal names a party on its lines'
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

CREATE OR REPLACE FUNCTION public.post_journal_atomic__unguarded(p_entry jsonb, p_lines jsonb)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
  v_id            uuid;
  v_existing      uuid;
  v_keys          text;
  v_total_debit   bigint;
  v_total_credit  bigint;
  v_my_firm       uuid;
  v_internal      uuid;
  v_reversed      uuid;
BEGIN
  -- Restates journal_entries' own RLS policies, which SECURITY DEFINER bypasses.
  IF auth.uid() IS NOT NULL THEN
    v_my_firm := public.get_my_firm_id();

    IF v_my_firm IS NULL THEN
      RAISE EXCEPTION 'post_journal_atomic: caller has no user record in this database'
        USING ERRCODE = '42501';
    END IF;

    IF (p_entry->>'firm_id')::uuid IS DISTINCT FROM v_my_firm THEN
      RAISE EXCEPTION 'post_journal_atomic: firm_id % is not the caller''s firm',
        p_entry->>'firm_id'
        USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_access_client(p_entry->>'client_id') THEN
      RAISE EXCEPTION 'post_journal_atomic: client % is not assigned to the caller',
        p_entry->>'client_id'
        USING ERRCODE = '42501';
    END IF;

    -- The firm's own internal client is Partner-only (migration 073's pattern).
    v_internal := public.my_internal_client_id();
    IF v_internal IS NOT NULL
       AND (p_entry->>'client_id')::uuid = v_internal
       AND COALESCE(public.get_my_role(), '') <> 'Partner' THEN
      RAISE EXCEPTION 'post_journal_atomic: only a Partner may post to the firm''s internal client'
        USING ERRCODE = '42501';
    END IF;
  END IF;

  SELECT COALESCE(sum(COALESCE((l->>'debit_paise')::bigint, 0)), 0),
         COALESCE(sum(COALESCE((l->>'credit_paise')::bigint, 0)), 0)
    INTO v_total_debit, v_total_credit
    FROM jsonb_array_elements(p_lines) AS l;

  IF v_total_debit <> v_total_credit THEN
    RAISE EXCEPTION 'post_journal_atomic: journal imbalance debit=% credit=% for ref=%',
      v_total_debit, v_total_credit, p_entry->>'reference_no';
  END IF;
  IF v_total_debit = 0 THEN
    RAISE EXCEPTION 'post_journal_atomic: refusing to post a zero-value journal entry for ref=%',
      p_entry->>'reference_no';
  END IF;

  SELECT string_agg(quote_ident(k), ', ')
    INTO v_keys
    FROM jsonb_object_keys(p_entry) AS k;
  IF v_keys IS NULL THEN
    RAISE EXCEPTION 'post_journal_atomic: empty entry payload';
  END IF;

  BEGIN
    EXECUTE format(
      'INSERT INTO public.journal_entries (%1$s) '
      'SELECT %1$s FROM jsonb_populate_record(NULL::public.journal_entries, $1) '
      'RETURNING id', v_keys
    ) INTO v_id USING p_entry;
  EXCEPTION WHEN unique_violation THEN
    SELECT id INTO v_existing
      FROM public.journal_entries
     WHERE firm_id      = (p_entry->>'firm_id')::uuid
       AND client_id    = (p_entry->>'client_id')::uuid
       AND reference_no = p_entry->>'reference_no'
       AND entry_date   = (p_entry->>'entry_date')::date
       AND deleted_at IS NULL
     ORDER BY created_at
     LIMIT 1;
    RETURN v_existing;
  END;

  INSERT INTO public.journal_lines (
    journal_entry_id, account_id, debit_paise, credit_paise, narration,
    txn_currency, base_currency, exchange_rate, txn_debit, txn_credit,
    rate_source, rate_type, rate_date, line_order, cost_centre_id,
    customer_id, vendor_id, settles_invoice_id, settles_bill_id
  )
  SELECT
    v_id,
    (l->>'account_id')::uuid,
    COALESCE((l->>'debit_paise')::bigint, 0),
    COALESCE((l->>'credit_paise')::bigint, 0),
    l->>'narration',
    COALESCE(NULLIF(l->>'txn_currency', ''), 'INR'),
    COALESCE(NULLIF(l->>'base_currency', ''), 'INR'),
    COALESCE((l->>'exchange_rate')::numeric, 1),
    NULLIF(l->>'txn_debit', '')::bigint,
    NULLIF(l->>'txn_credit', '')::bigint,
    l->>'rate_source',
    COALESCE(NULLIF(l->>'rate_type', ''), 'booking'),
    NULLIF(l->>'rate_date', '')::date,
    -- WITH ORDINALITY is 1-based; the column is 0-based so it reads as an
    -- index. A caller that sent its own line_order still wins, which is what
    -- lets manual_journal_service re-number an edited voucher.
    COALESCE((l->>'line_order')::integer, (ord - 1)::integer),
    -- ACC-13. Absent or empty is NULL, which is the NORM rather than an
    -- omission: a bank leg and a tax leg belong to no cost centre, and only
    -- the expense and revenue legs of a voucher carry one. The dimension
    -- never touches the double entry — the balance guard above is unchanged.
    NULLIF(l->>'cost_centre_id', '')::uuid,
    NULLIF(l->>'customer_id', '')::uuid,
    NULLIF(l->>'vendor_id', '')::uuid,
    NULLIF(l->>'settles_invoice_id', '')::uuid,
    NULLIF(l->>'settles_bill_id', '')::uuid
  FROM jsonb_array_elements(p_lines) WITH ORDINALITY AS t(l, ord);

  -- ── NEW ────────────────────────────────────────────────────────────────────
  -- This entry IS a reversal, so stamp the original in the same transaction.
  --
  -- The firm_id match is not redundant with the guard above: it pins the stamp
  -- to the firm whose payload was just validated, so a forged reversal_of
  -- cannot reach another tenant's row even though SECURITY DEFINER means RLS
  -- is not running.
  --
  -- COALESCE(is_reversed, false) = false is load-bearing, not defensive.
  -- prevent_posted_journal_update permits the flip only FROM false; attempting
  -- it on an already-stamped row RAISES. Without this predicate a re-post of
  -- the same reversal would error instead of being the no-op it should be.
  v_reversed := NULLIF(p_entry->>'reversal_of', '')::uuid;
  IF v_reversed IS NOT NULL THEN
    UPDATE public.journal_entries
       SET is_reversed = true
     WHERE id = v_reversed
       AND firm_id = (p_entry->>'firm_id')::uuid
       AND COALESCE(is_reversed, false) = false;
  END IF;

  RETURN v_id;
END
$function$;

CREATE OR REPLACE FUNCTION public.edit_posted_journal__unguarded(p_firm uuid, p_client uuid, p_entry_id uuid, p_lines jsonb, p_narration text DEFAULT NULL::text, p_reference_no text DEFAULT NULL::text, p_entry_date date DEFAULT NULL::date, p_actor uuid DEFAULT NULL::uuid)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
    v_entry      public.journal_entries;
    v_new_date   date;
    v_reason     text;
    v_debit      bigint;
    v_credit     bigint;
    v_count      int;
BEGIN
    SELECT * INTO v_entry
      FROM public.journal_entries
     WHERE id = p_entry_id AND firm_id = p_firm AND client_id = p_client
       AND deleted_at IS NULL
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Journal entry not found.' USING ERRCODE = 'no_data_found';
    END IF;

    -- (1) Manual only — the gate migration 275 gave the discard path, in the
    -- same words, because it is the same rule about the same entries.
    IF COALESCE(v_entry.source_type, '') <> 'manual' THEN
        RAISE EXCEPTION
            'This entry was posted automatically from a %. Correct the document '
            'itself — editing its journal would leave the document and the '
            'ledger saying different things.',
            COALESCE(NULLIF(v_entry.source_type, ''), 'source document');
    END IF;

    IF COALESCE(v_entry.is_reversed, FALSE) THEN
        RAISE EXCEPTION 'This entry has been reversed and can no longer be edited.';
    END IF;

    v_new_date := COALESCE(p_entry_date, v_entry.entry_date);

    -- BOTH dates are checked. Moving an entry OUT of a locked period is as much
    -- a change to that period's numbers as editing one already in it, and a
    -- check on the new date alone would let a locked year be quietly emptied.
    v_reason := public.journal_period_lock_reason(p_firm, p_client, v_entry.entry_date);
    IF v_reason IS NOT NULL THEN RAISE EXCEPTION '%', v_reason; END IF;
    IF v_new_date <> v_entry.entry_date THEN
        v_reason := public.journal_period_lock_reason(p_firm, p_client, v_new_date);
        IF v_reason IS NOT NULL THEN RAISE EXCEPTION '%', v_reason; END IF;
    END IF;

    SELECT count(*),
           COALESCE(sum((ln->>'debit_paise')::bigint), 0),
           COALESCE(sum((ln->>'credit_paise')::bigint), 0)
      INTO v_count, v_debit, v_credit
      FROM jsonb_array_elements(p_lines) ln;

    IF v_count < 2 THEN
        RAISE EXCEPTION 'A journal entry needs at least two lines.';
    END IF;
    -- Double entry. Integer paise on both sides, compared exactly — the same
    -- invariant post_journal_atomic enforces on the way in, enforced again on
    -- the way through, because an edit is a posting too.
    IF v_debit <> v_credit THEN
        RAISE EXCEPTION 'Unbalanced entry: debit % paise <> credit % paise.', v_debit, v_credit;
    END IF;

    PERFORM set_config('app.journal_edit', 'on', true);

    UPDATE public.journal_entries
       SET entry_date   = v_new_date,
           narration    = COALESCE(p_narration, narration),
           reference_no = COALESCE(p_reference_no, reference_no),
           updated_at   = now()
     WHERE id = p_entry_id;

    -- Replace rather than reconcile. The audit trigger records the deletes and
    -- the inserts, so the before/after of every figure survives in the log.
    DELETE FROM public.journal_lines WHERE journal_entry_id = p_entry_id;

    INSERT INTO public.journal_lines
        (journal_entry_id, account_id, debit_paise, credit_paise, narration, line_order,
         cost_centre_id, customer_id, vendor_id, settles_invoice_id, settles_bill_id)
    SELECT p_entry_id,
           (ln->>'account_id')::uuid,
           (ln->>'debit_paise')::bigint,
           (ln->>'credit_paise')::bigint,
           NULLIF(ln->>'narration', ''),
           -- The array the CA saved IS the order (migration 384). WITH
           -- ORDINALITY is 1-based and the column is 0-based.
           (ord - 1)::integer,
           -- ACC-13. THIS PATH REPLACES EVERY LINE, so without it a
           -- correction would silently WIPE the cost centre the CA had
           -- allocated — exactly the defect 384 fixed for line_order, on a
           -- dimension a departmental P&L is built from. 384's own comment
           -- recorded that this payload carries four keys per line;
           -- `manual_journal_service` now sends a fifth, and a test pins
           -- it, because a column the edit path does not read is a column
           -- the edit path erases.
           NULLIF(ln->>'cost_centre_id', '')::uuid,
           NULLIF(ln->>'customer_id', '')::uuid,
           NULLIF(ln->>'vendor_id', '')::uuid,
           NULLIF(ln->>'settles_invoice_id', '')::uuid,
           NULLIF(ln->>'settles_bill_id', '')::uuid
      FROM jsonb_array_elements(p_lines) WITH ORDINALITY AS t(ln, ord);

    PERFORM set_config('app.journal_edit', '', true);

    -- The passbook's triggers are additive-only and did not see any of the
    -- above. Rebuild, then PROVE it — an unasserted rebuild is how 249's drift
    -- went unnoticed in the first place.
    PERFORM public.apb_rebuild_client(p_firm, p_client);
    PERFORM public.apb_assert_no_drift();

    RETURN jsonb_build_object(
        'id', p_entry_id,
        'entry_date', v_new_date,
        'lines', v_count,
        'total_debit_paise', v_debit,
        'total_credit_paise', v_credit,
        'edited_by', p_actor
    );
END;
$function$;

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

-- What a set of settlements does to the documents they name: `p_moves` is [{"invoice": uuid|null, "bill": uuid|null, "paise": signed}], already one row a document.
CREATE OR REPLACE FUNCTION public.move_documents_a_journal_settles(p_moves jsonb)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $fn$
DECLARE
    m      record;
    v_inv  public.client_sales_invoices;
    v_bill public.purchase_bills;
    v_paid bigint;
BEGIN
    FOR m IN SELECT (x->>'invoice')::uuid AS invoice, (x->>'bill')::uuid AS bill, (x->>'paise')::bigint AS paise
               FROM jsonb_array_elements(p_moves) x WHERE (x->>'paise')::bigint <> 0 ORDER BY 1, 2 LOOP
        IF m.invoice IS NOT NULL THEN
            SELECT * INTO v_inv FROM public.client_sales_invoices WHERE id = m.invoice FOR UPDATE;
            IF m.paise > 0 THEN
                IF v_inv.deleted_at IS NOT NULL OR v_inv.status IN ('draft', 'cancelled') THEN
                    RAISE EXCEPTION 'JOURNAL_SETTLES_NOT_LIVE|invoice|%', COALESCE(v_inv.invoice_no, '') USING ERRCODE = '23514';
                END IF;
                IF upper(COALESCE(v_inv.txn_currency, 'INR')) <> 'INR' THEN
                    RAISE EXCEPTION 'JOURNAL_SETTLES_FOREIGN|invoice|%', COALESCE(v_inv.invoice_no, '') USING ERRCODE = '23514';
                END IF;
                IF m.paise > v_inv.outstanding_paise THEN
                    RAISE EXCEPTION 'JOURNAL_SETTLES_TOO_MUCH|invoice|%|%', COALESCE(v_inv.invoice_no, ''), v_inv.outstanding_paise USING ERRCODE = '23514';
                END IF;
            END IF;
            v_paid := GREATEST(COALESCE(v_inv.paid_paise, 0) + m.paise, 0);
            UPDATE public.client_sales_invoices
               SET paid_paise = v_paid, updated_at = now(),
                   status = CASE WHEN status IN ('draft', 'cancelled') THEN status
                                 WHEN v_paid + COALESCE(credited_paise, 0) >= COALESCE(total_paise, 0) + COALESCE(debit_note_paise, 0) THEN 'paid'
                                 WHEN v_paid > 0 THEN 'partially_paid' ELSE 'issued' END
             WHERE id = m.invoice;
        ELSE
            SELECT * INTO v_bill FROM public.purchase_bills WHERE id = m.bill FOR UPDATE;
            IF m.paise > 0 THEN
                IF v_bill.deleted_at IS NOT NULL OR v_bill.status IN ('draft', 'cancelled') THEN
                    RAISE EXCEPTION 'JOURNAL_SETTLES_NOT_LIVE|bill|%', COALESCE(v_bill.bill_no, '') USING ERRCODE = '23514';
                END IF;
                IF upper(COALESCE(v_bill.txn_currency, 'INR')) <> 'INR' THEN
                    RAISE EXCEPTION 'JOURNAL_SETTLES_FOREIGN|bill|%', COALESCE(v_bill.bill_no, '') USING ERRCODE = '23514';
                END IF;
                IF m.paise > v_bill.outstanding_paise THEN
                    RAISE EXCEPTION 'JOURNAL_SETTLES_TOO_MUCH|bill|%|%', COALESCE(v_bill.bill_no, ''), v_bill.outstanding_paise USING ERRCODE = '23514';
                END IF;
            END IF;
            v_paid := GREATEST(COALESCE(v_bill.paid_paise, 0) + m.paise, 0);
            UPDATE public.purchase_bills
               SET paid_paise = v_paid, updated_at = now(),
                   status = CASE WHEN status IN ('draft', 'cancelled') THEN status
                                 WHEN v_paid + COALESCE(debited_paise, 0) >= COALESCE(net_payable_paise, 0) + COALESCE(credit_note_paise, 0) THEN 'paid'
                                 WHEN v_paid > 0 THEN 'partially_paid' ELSE 'received' END
             WHERE id = m.bill;
        END IF;
    END LOOP;
END
$fn$;
REVOKE ALL ON FUNCTION public.move_documents_a_journal_settles(jsonb) FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.journal_lines_settle_what_they_name()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $fn$
DECLARE
    v_moves jsonb;
BEGIN
    SELECT jsonb_agg(jsonb_build_object('invoice', t.settles_invoice_id, 'bill', t.settles_bill_id, 'paise', t.paise)) INTO v_moves
      FROM (SELECT l.settles_invoice_id, l.settles_bill_id,
                   (CASE TG_OP WHEN 'INSERT' THEN 1 ELSE -1 END)
                   * SUM(CASE WHEN l.settles_invoice_id IS NOT NULL THEN l.credit_paise - l.debit_paise ELSE l.debit_paise - l.credit_paise END)::bigint AS paise
              FROM moved_lines l
              JOIN public.journal_entries je ON je.id = l.journal_entry_id
             WHERE (l.settles_invoice_id IS NOT NULL OR l.settles_bill_id IS NOT NULL) AND je.is_posted AND je.deleted_at IS NULL
             GROUP BY l.settles_invoice_id, l.settles_bill_id) t;
    IF v_moves IS NOT NULL THEN PERFORM public.move_documents_a_journal_settles(v_moves); END IF;
    RETURN NULL;
END
$fn$;
REVOKE ALL ON FUNCTION public.journal_lines_settle_what_they_name() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS journal_lines_settle_ins ON public.journal_lines;
CREATE TRIGGER journal_lines_settle_ins AFTER INSERT ON public.journal_lines REFERENCING NEW TABLE AS moved_lines
  FOR EACH STATEMENT EXECUTE FUNCTION public.journal_lines_settle_what_they_name();
DROP TRIGGER IF EXISTS journal_lines_settle_del ON public.journal_lines;
CREATE TRIGGER journal_lines_settle_del AFTER DELETE ON public.journal_lines REFERENCING OLD TABLE AS moved_lines
  FOR EACH STATEMENT EXECUTE FUNCTION public.journal_lines_settle_what_they_name();

-- An entry that starts to count (a draft posted) or stops counting (an entry deleted) takes its lines' settlements with it, all of a statement at once.
CREATE OR REPLACE FUNCTION public.journal_entries_settle_what_their_lines_name()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $fn$
DECLARE
    v_moves jsonb;
BEGIN
    SELECT jsonb_agg(jsonb_build_object('invoice', t.settles_invoice_id, 'bill', t.settles_bill_id, 'paise', t.paise)) INTO v_moves
      FROM (SELECT l.settles_invoice_id, l.settles_bill_id,
                   SUM((CASE WHEN n.is_posted AND n.deleted_at IS NULL THEN 1 ELSE -1 END)
                       * (CASE WHEN l.settles_invoice_id IS NOT NULL THEN l.credit_paise - l.debit_paise ELSE l.debit_paise - l.credit_paise END))::bigint AS paise
              FROM new_entries n
              JOIN old_entries o ON o.id = n.id
              JOIN public.journal_lines l ON l.journal_entry_id = n.id
             WHERE (o.is_posted AND o.deleted_at IS NULL) IS DISTINCT FROM (n.is_posted AND n.deleted_at IS NULL)
               AND (l.settles_invoice_id IS NOT NULL OR l.settles_bill_id IS NOT NULL)
             GROUP BY l.settles_invoice_id, l.settles_bill_id) t;
    IF v_moves IS NOT NULL THEN PERFORM public.move_documents_a_journal_settles(v_moves); END IF;
    RETURN NULL;
END
$fn$;
REVOKE ALL ON FUNCTION public.journal_entries_settle_what_their_lines_name() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS journal_entries_settle_upd ON public.journal_entries;
CREATE TRIGGER journal_entries_settle_upd AFTER UPDATE ON public.journal_entries REFERENCING OLD TABLE AS old_entries NEW TABLE AS new_entries
  FOR EACH STATEMENT EXECUTE FUNCTION public.journal_entries_settle_what_their_lines_name();

COMMIT;
