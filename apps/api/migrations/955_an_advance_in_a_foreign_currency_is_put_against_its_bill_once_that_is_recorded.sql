-- Migration 955: an advance in a foreign currency is put against its bill or invoice once that is recorded (POST-A-957).
--
-- WHAT IS WRONG TODAY
--   Money paid to a supplier abroad before its bill, or received from a customer abroad before its invoice, stays "unallocated" for
--   ever. Re-allocation moves rupees only, so it refuses anything foreign and tells the person to reverse the payment and record it
--   again, which since migration 954 would reverse the tax deducted on it as well. The bill reads as unpaid and the advance as idle.
--
-- WHAT THIS DOES
--   1. Three columns on each allocation table: the day a part was applied (NULL = with the payment itself), what that part of the
--      advance was carried at in rupees, and the entry that recorded the exchange difference. The rule that a payment names a bill
--      once is kept for the rows written with the payment, so more of an advance can go to the same bill later.
--   2. `apply_foreign_advance_atomic`: together or not at all, under locks taken in one order,
--        * the payment (or receipt) is this client's, live, in that currency, names no bill on its own row, and still has what the
--          caller read of it;
--        * each bill (or invoice) is this client's and this party's, in that currency, received or issued and not cancelled, still
--          reads what the caller read, and has that much left; its paid amounts and status move;
--        * the exchange difference, what the advance was carried at less what the bill was booked at, is one entry dated the day of
--          application, posted through `post_journal_atomic`, with one record in `fx_adjustments` per bill that has a difference
--          (AS 11 paragraph 13: a difference arising on settlement is income or expense of the period in which it arises);
--        * the allocation rows, and what is left of the advance.
--      Nothing is converted here: the rupee figures are the caller's and are checked by the compare under the lock.
--   3. Two reads that place a settlement on a day learn the day of application: `party_opening_position` (the opening of a
--      customer's or supplier's statement; migration 944's body, two sums changed and two arms added) and
--      `trade_payables_by_supplier_class` (the balance sheet's split at a date; migration 867's body, one line changed).
--
-- Reversible: 955_..._rollback.sql puts both reads back and drops the function. It refuses while an application is on record, because
--   without the columns its exchange difference could no longer be explained.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.purchase_payment_allocations
  ADD COLUMN IF NOT EXISTS applied_on date,
  ADD COLUMN IF NOT EXISTS advance_paise bigint,
  ADD COLUMN IF NOT EXISTS fx_entry_id uuid;
ALTER TABLE public.receipt_allocations
  ADD COLUMN IF NOT EXISTS applied_on date,
  ADD COLUMN IF NOT EXISTS advance_paise bigint,
  ADD COLUMN IF NOT EXISTS fx_entry_id uuid;

ALTER TABLE public.purchase_payment_allocations DROP CONSTRAINT IF EXISTS purchase_payment_allocations_an_application_is_whole;
ALTER TABLE public.purchase_payment_allocations ADD CONSTRAINT purchase_payment_allocations_an_application_is_whole CHECK (
  (applied_on IS NULL AND advance_paise IS NULL AND fx_entry_id IS NULL)
  OR (applied_on IS NOT NULL AND advance_paise IS NOT NULL AND advance_paise >= 0 AND COALESCE(allocated_txn, 0) > 0
      AND (fx_entry_id IS NOT NULL OR advance_paise = allocated_paise)));
ALTER TABLE public.receipt_allocations DROP CONSTRAINT IF EXISTS receipt_allocations_an_application_is_whole;
ALTER TABLE public.receipt_allocations ADD CONSTRAINT receipt_allocations_an_application_is_whole CHECK (
  (applied_on IS NULL AND advance_paise IS NULL AND fx_entry_id IS NULL)
  OR (applied_on IS NOT NULL AND advance_paise IS NOT NULL AND advance_paise >= 0 AND COALESCE(allocated_txn, 0) > 0
      AND (fx_entry_id IS NOT NULL OR advance_paise = allocated_paise)));

-- One payment settles one bill once, and may then have more of itself put against that bill on a later day: the rule stays for the rows
-- written with the payment and lets an application be its own row.
ALTER TABLE public.purchase_payment_allocations DROP CONSTRAINT IF EXISTS purchase_payment_allocations_purchase_payment_id_purchase_b_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_purchase_payment_allocations_with_the_payment
  ON public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id) WHERE applied_on IS NULL;
ALTER TABLE public.receipt_allocations DROP CONSTRAINT IF EXISTS receipt_allocations_receipt_id_sales_invoice_id_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_receipt_allocations_with_the_receipt
  ON public.receipt_allocations (receipt_id, sales_invoice_id) WHERE applied_on IS NULL;

COMMENT ON COLUMN public.purchase_payment_allocations.applied_on IS 'The day this part of an advance was put against the bill; NULL where the payment settled the bill itself (migration 955).';
COMMENT ON COLUMN public.purchase_payment_allocations.advance_paise IS 'What this part of the advance was carried at in rupees; allocated_paise is what the bill was booked at.';
COMMENT ON COLUMN public.receipt_allocations.applied_on IS 'The day this part of an advance was put against the invoice; NULL where the receipt settled the invoice itself (migration 955).';
COMMENT ON COLUMN public.receipt_allocations.advance_paise IS 'What this part of the advance was carried at in rupees; allocated_paise is what the invoice was booked at.';

CREATE OR REPLACE FUNCTION public.apply_foreign_advance_atomic(p_apply jsonb, p_journal_entry jsonb, p_journal_lines jsonb)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $fn$
DECLARE
  v_kind      text := p_apply->>'kind';                               -- 'payment' or 'receipt'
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
  v_new_txn   bigint;
  v_status    text;
  v_alloc     uuid;
  v_out       jsonb := '[]'::jsonb;
  v_reason    text;
BEGIN
  IF v_kind IS NULL OR v_kind NOT IN ('payment', 'receipt') THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: say whether a payment or a receipt is applied';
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
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % has been reversed', v_kind, v_advance.doc_no;
  END IF;
  IF v_advance.named IS NOT NULL OR v_ccy = 'INR' OR v_advance.ccy <> v_ccy THEN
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
  v_moved := CASE WHEN v_kind = 'payment' THEN v_booked - v_carried ELSE v_carried - v_booked END;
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
    IF v_kind = 'payment' THEN
      SELECT b.id, b.bill_no AS doc_no, b.vendor_id AS party, b.bill_date AS on_date, b.status, upper(COALESCE(b.txn_currency, 'INR')) AS ccy,
             COALESCE(b.txn_net_payable, 0) AS txn, COALESCE(b.paid_txn, 0) AS paid_txn, COALESCE(b.paid_paise, 0) AS paid,
             COALESCE(b.debited_paise, 0) AS lowered, COALESCE(b.net_payable_paise, 0) + COALESCE(b.credit_note_paise, 0) AS payable
        INTO v_doc FROM public.purchase_bills b
       WHERE b.id = (v_row->>'document_id')::uuid AND b.firm_id = v_firm AND b.client_id = v_client FOR NO KEY UPDATE;
    ELSE
      SELECT i.id, i.invoice_no AS doc_no, i.customer_id AS party, i.invoice_date AS on_date, i.status, upper(COALESCE(i.txn_currency, 'INR')) AS ccy,
             COALESCE(i.txn_total, 0) AS txn, COALESCE(i.paid_txn, 0) AS paid_txn, COALESCE(i.paid_paise, 0) AS paid,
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
       OR v_doc.lowered IS DISTINCT FROM NULLIF(v_row->>'expect_lowered_paise', '')::bigint THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % changed while this was being prepared', v_doc.doc_no USING ERRCODE = 'VP001';
    END IF;
    IF v_f <= 0 OR v_r < 0 OR v_a < 0 OR v_f > v_doc.txn - v_doc.paid_txn OR v_doc.paid + v_r + v_doc.lowered > v_doc.payable THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % is more than % has left', v_f, v_doc.doc_no;
    END IF;
    v_new_txn := v_doc.paid_txn + v_f;
    v_status := CASE WHEN v_new_txn >= v_doc.txn THEN 'paid' ELSE 'partially_paid' END;
    IF v_kind = 'payment' THEN
      UPDATE public.purchase_bills SET paid_paise = v_doc.paid + v_r, paid_txn = v_new_txn, status = v_status, updated_at = now() WHERE id = v_doc.id;
      INSERT INTO public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_paid_id, v_doc.id, v_r, v_f, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    ELSE
      UPDATE public.client_sales_invoices SET paid_paise = v_doc.paid + v_r, paid_txn = v_new_txn, status = v_status, updated_at = now() WHERE id = v_doc.id;
      INSERT INTO public.receipt_allocations (receipt_id, sales_invoice_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_paid_id, v_doc.id, v_r, v_f, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    END IF;
    IF v_a <> v_r THEN
      INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate,
                                         base_delta_paise, journal_entry_id, rate_source, created_by)
      VALUES (v_firm, v_client, 'realized', CASE WHEN v_kind = 'payment' THEN 'purchase_payment_allocation' ELSE 'receipt_allocation' END, v_alloc,
              v_ccy, NULLIF(v_row->>'document_rate', '')::numeric, NULLIF(p_apply->>'settlement_rate', '')::numeric,
              CASE WHEN v_kind = 'payment' THEN v_r - v_a ELSE v_a - v_r END, v_entry, 'advance', NULLIF(p_apply->>'created_by', '')::uuid);
    END IF;
    v_out := v_out || jsonb_build_object('allocation_id', v_alloc, 'document_id', v_doc.id, 'document_no', v_doc.doc_no, 'txn', v_f,
                                         'booked_paise', v_r, 'advance_paise', v_a, 'new_status', v_status);
  END LOOP;

  -- 4. What is left of the advance.
  IF v_kind = 'payment' THEN
    UPDATE public.purchase_payments SET unallocated_paise = v_advance.carried - v_carried, updated_at = now() WHERE id = v_paid_id;
  ELSE
    UPDATE public.receipts SET unallocated_paise = v_advance.carried - v_carried, updated_at = now() WHERE id = v_paid_id;
  END IF;
  RETURN jsonb_build_object('allocations', v_out, 'journal_entry_id', v_entry, 'realized_fx_paise', v_moved,
                            'left_txn', v_left_txn - v_txn, 'unallocated_paise', v_advance.carried - v_carried);
END
$fn$;

COMMENT ON FUNCTION public.apply_foreign_advance_atomic(jsonb, jsonb, jsonb) IS
    'Puts what is left of a foreign-currency payment or receipt against bills or invoices recorded since, with the exchange difference, in one transaction (migration 955). The service role only.';
REVOKE ALL ON FUNCTION public.apply_foreign_advance_atomic(jsonb, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.apply_foreign_advance_atomic(jsonb, jsonb, jsonb) TO service_role;

-- ── the opening of a party's statement: migration 944's body, with the day of application ──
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

-- ── trade payables at a date: migration 867's body, one line changed ──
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
        SELECT a.purchase_bill_id, n.debit_note_date, a.allocated_paise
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

COMMIT;
