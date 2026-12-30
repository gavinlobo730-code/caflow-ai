-- Migration 1007: a customer's or a supplier's credit is paid back, and an application of it is taken back (POST-A-969).
--
-- WHAT WAS MISSING
--   Money received or paid before its document, and what is left of a credit note or a debit note, could be put against another document and nothing else. The money could not be
--   sent back to the customer (or received back from the supplier) against it: a manual journal moved the bank and the party's account, and the credit still showed as
--   unused. And one put against the wrong document could not be taken off it.
--
-- WHAT THIS ADDS
--   1. refunded_paise and refunded_txn on a receipt and on a payment: what was paid back of it, in rupees and in its currency. A credit or debit note keeps what has gone from it in its own
--      applied figures, so it needs none.
--   2. taken_back_on and take_back_entry_id on the four allocation tables: an application is undone by saying when, and the row stays.
--   3. party_refunds and party_refund_lines: the refund, with its entry, and which credits it paid back.
--   4. refund_party_credit_atomic, reverse_party_refund_atomic and take_back_application_atomic: each one transaction, the server's alone, on the shape of
--      apply_foreign_advance_atomic (migration 955, last restated by 1006).
--   5. Five functions restated from their last definitions: the check on whom a journal line may name (a refund's line names its party, as a manual journal's does), the
--      party ledger, a statement's opening position and what suppliers were owed on a past day, which follow, and the application, which counts what was paid back as gone.
--
-- THE LAW. The Companies Act 2013 s.128(1) asks for books that give a true and fair view on an accrual basis and double entry; AS 11 paragraph 13 takes the exchange difference on
-- settling a monetary item to the statement of profit and loss of the period. No figure of either is held here.

BEGIN;

ALTER TABLE public.receipts
  ADD COLUMN IF NOT EXISTS refunded_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS refunded_txn   BIGINT NOT NULL DEFAULT 0;
ALTER TABLE public.purchase_payments
  ADD COLUMN IF NOT EXISTS refunded_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS refunded_txn   BIGINT NOT NULL DEFAULT 0;
ALTER TABLE public.receipts DROP CONSTRAINT IF EXISTS receipts_refunded_is_not_negative;
ALTER TABLE public.receipts ADD CONSTRAINT receipts_refunded_is_not_negative CHECK (refunded_paise >= 0 AND refunded_txn >= 0);
ALTER TABLE public.purchase_payments DROP CONSTRAINT IF EXISTS purchase_payments_refunded_is_not_negative;
ALTER TABLE public.purchase_payments ADD CONSTRAINT purchase_payments_refunded_is_not_negative CHECK (refunded_paise >= 0 AND refunded_txn >= 0);
COMMENT ON COLUMN public.receipts.refunded_paise IS 'Migration 1007: what was paid back of this receipt, in rupees as the receipt is carried. Not in unallocated_paise any more.';
COMMENT ON COLUMN public.purchase_payments.refunded_paise IS 'Migration 1007: what the supplier paid back of this payment, in rupees as the payment is carried. Not in unallocated_paise any more.';

ALTER TABLE public.receipt_allocations
  ADD COLUMN IF NOT EXISTS taken_back_on      DATE,
  ADD COLUMN IF NOT EXISTS take_back_entry_id UUID;
COMMENT ON COLUMN public.receipt_allocations.taken_back_on IS 'Migration 1007: the day this application was undone. The row stays, and settles nothing.';
ALTER TABLE public.purchase_payment_allocations
  ADD COLUMN IF NOT EXISTS taken_back_on      DATE,
  ADD COLUMN IF NOT EXISTS take_back_entry_id UUID;
COMMENT ON COLUMN public.purchase_payment_allocations.taken_back_on IS 'Migration 1007: the day this application was undone. The row stays, and settles nothing.';
ALTER TABLE public.credit_note_allocations
  ADD COLUMN IF NOT EXISTS taken_back_on      DATE,
  ADD COLUMN IF NOT EXISTS take_back_entry_id UUID;
COMMENT ON COLUMN public.credit_note_allocations.taken_back_on IS 'Migration 1007: the day this application was undone. The row stays, and settles nothing.';
ALTER TABLE public.debit_note_allocations
  ADD COLUMN IF NOT EXISTS taken_back_on      DATE,
  ADD COLUMN IF NOT EXISTS take_back_entry_id UUID;
COMMENT ON COLUMN public.debit_note_allocations.taken_back_on IS 'Migration 1007: the day this application was undone. The row stays, and settles nothing.';

CREATE TABLE IF NOT EXISTS public.party_refunds (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    -- exactly one of the two: money sent back to a customer, or received back from a supplier
    customer_id      UUID REFERENCES public.customers(id),
    vendor_id        UUID REFERENCES public.vendors(id),
    refund_no        TEXT NOT NULL,
    refund_date      DATE NOT NULL,
    txn_currency     CHAR(3) NOT NULL DEFAULT 'INR',
    exchange_rate    NUMERIC(18, 8) NOT NULL DEFAULT 1,
    -- what was given back, in the currency of the credits; in rupees as they were carried; and what the bank moved
    txn_amount       BIGINT NOT NULL,
    carried_paise    BIGINT NOT NULL,
    amount_paise     BIGINT NOT NULL,
    payment_mode     TEXT NOT NULL DEFAULT 'bank' CHECK (payment_mode IN ('bank', 'cash', 'cheque', 'upi', 'neft', 'rtgs', 'online')),
    bank_account_id  UUID REFERENCES public.bank_accounts(id),
    reference_no     TEXT,
    notes            TEXT,
    journal_entry_id UUID NOT NULL REFERENCES public.journal_entries(id),
    is_reversed      BOOLEAN NOT NULL DEFAULT false,
    reversed_on      DATE,
    reversal_entry_id UUID REFERENCES public.journal_entries(id),
    created_by       UUID REFERENCES public.users(id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT party_refunds_one_party CHECK ((customer_id IS NULL) <> (vendor_id IS NULL)),
    CONSTRAINT party_refunds_amounts CHECK (txn_amount > 0 AND carried_paise > 0 AND amount_paise > 0),
    CONSTRAINT party_refunds_rupees_are_worth_themselves CHECK (txn_currency <> 'INR' OR (txn_amount = carried_paise AND carried_paise = amount_paise)),
    CONSTRAINT party_refunds_reversed_whole CHECK (is_reversed = (reversed_on IS NOT NULL) AND is_reversed = (reversal_entry_id IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS party_refunds_number_idx ON public.party_refunds (firm_id, client_id, refund_no);
CREATE INDEX IF NOT EXISTS party_refunds_client_idx ON public.party_refunds (client_id, refund_date);
CREATE INDEX IF NOT EXISTS party_refunds_customer_idx ON public.party_refunds (customer_id) WHERE customer_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS party_refunds_vendor_idx ON public.party_refunds (vendor_id) WHERE vendor_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS party_refunds_entry_idx ON public.party_refunds (journal_entry_id);
CREATE INDEX IF NOT EXISTS party_refunds_reversal_idx ON public.party_refunds (reversal_entry_id) WHERE reversal_entry_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS party_refunds_bank_idx ON public.party_refunds (bank_account_id) WHERE bank_account_id IS NOT NULL;
COMMENT ON TABLE public.party_refunds IS 'Migration 1007: a credit paid back, to a customer or by a supplier. Written by refund_party_credit_atomic with its entry.';

CREATE TABLE IF NOT EXISTS public.party_refund_lines (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    refund_id           UUID NOT NULL REFERENCES public.party_refunds(id) ON DELETE CASCADE,
    receipt_id          UUID REFERENCES public.receipts(id),
    credit_note_id      UUID REFERENCES public.credit_notes(id),
    purchase_payment_id UUID REFERENCES public.purchase_payments(id),
    debit_note_id       UUID REFERENCES public.debit_notes(id),
    txn_amount          BIGINT NOT NULL CHECK (txn_amount > 0),
    carried_paise       BIGINT NOT NULL CHECK (carried_paise >= 0),
    CONSTRAINT party_refund_lines_one_credit CHECK (num_nonnulls(receipt_id, credit_note_id, purchase_payment_id, debit_note_id) = 1)
);
CREATE INDEX IF NOT EXISTS party_refund_lines_refund_idx ON public.party_refund_lines (refund_id);
CREATE INDEX IF NOT EXISTS party_refund_lines_receipt_idx ON public.party_refund_lines (receipt_id) WHERE receipt_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS party_refund_lines_credit_note_idx ON public.party_refund_lines (credit_note_id) WHERE credit_note_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS party_refund_lines_payment_idx ON public.party_refund_lines (purchase_payment_id) WHERE purchase_payment_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS party_refund_lines_debit_note_idx ON public.party_refund_lines (debit_note_id) WHERE debit_note_id IS NOT NULL;
COMMENT ON TABLE public.party_refund_lines IS 'Migration 1007: which credits a refund paid back, and how much of each, in the credit''s currency and in rupees as it was carried.';

ALTER TABLE public.party_refunds ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "party_refunds_firm_isolation" ON public.party_refunds;
CREATE POLICY "party_refunds_firm_isolation" ON public.party_refunds
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "party_refunds_assignment_scope" ON public.party_refunds;
CREATE POLICY "party_refunds_assignment_scope" ON public.party_refunds
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "party_refunds_internal_partner_only" ON public.party_refunds;
CREATE POLICY "party_refunds_internal_partner_only" ON public.party_refunds
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "party_refunds_ro_insert" ON public.party_refunds;
CREATE POLICY "party_refunds_ro_insert" ON public.party_refunds
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "party_refunds_ro_update" ON public.party_refunds;
CREATE POLICY "party_refunds_ro_update" ON public.party_refunds
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "party_refunds_ro_delete" ON public.party_refunds;
CREATE POLICY "party_refunds_ro_delete" ON public.party_refunds
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.party_refunds FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.party_refunds TO service_role;

ALTER TABLE public.party_refund_lines ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "party_refund_lines_parent_visible" ON public.party_refund_lines;
CREATE POLICY "party_refund_lines_parent_visible" ON public.party_refund_lines
  FOR ALL TO authenticated
  USING (EXISTS (SELECT 1 FROM public.party_refunds r WHERE r.id = refund_id))
  WITH CHECK (EXISTS (SELECT 1 FROM public.party_refunds r WHERE r.id = refund_id));
REVOKE ALL ON public.party_refund_lines FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.party_refund_lines TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.party_refunds');
    PERFORM public.guard_member_firm('public.party_refunds');
    PERFORM public.guard_journal_entry('public.party_refunds', 'journal_entry_id');
    PERFORM public.guard_journal_entry('public.party_refunds', 'reversal_entry_id');
END $$;

-- What is left of one credit, its row locked: a receipt's or a payment's own unallocated money, or what an issued note has not given yet. The one place the four are told apart for
-- the three functions below. `left_txn` is in its own currency; a credit in rupees has one figure.
CREATE OR REPLACE FUNCTION public.lock_a_partys_credit(p_kind text, p_id uuid, p_firm uuid, p_client uuid)
 RETURNS TABLE(id uuid, doc_no text, party uuid, on_date date, gone boolean, ccy text, left_txn bigint, carried_paise bigint)
 LANGUAGE plpgsql
 SET search_path TO public, pg_temp
AS $function$
BEGIN
  IF p_kind = 'receipt' THEN
    RETURN QUERY SELECT r.id, r.receipt_no, r.customer_id, r.receipt_date, COALESCE(r.is_reversed, false), upper(COALESCE(r.txn_currency, 'INR'))::text,
           CASE WHEN COALESCE(r.txn_currency, 'INR') = 'INR' THEN COALESCE(r.unallocated_paise, 0)
                ELSE COALESCE(r.txn_amount, 0) - r.refunded_txn - (SELECT COALESCE(sum(a.allocated_txn), 0)::bigint FROM public.receipt_allocations a
                                                                    WHERE a.receipt_id = r.id AND NOT COALESCE(a.is_voided, false)) END,
           COALESCE(r.unallocated_paise, 0)
      FROM public.receipts r WHERE r.id = p_id AND r.firm_id = p_firm AND r.client_id = p_client FOR NO KEY UPDATE;
  ELSIF p_kind = 'payment' THEN
    RETURN QUERY SELECT p.id, p.payment_no, p.vendor_id, p.payment_date, COALESCE(p.is_reversed, false) OR p.purchase_bill_id IS NOT NULL, upper(COALESCE(p.txn_currency, 'INR'))::text,
           CASE WHEN COALESCE(p.txn_currency, 'INR') = 'INR' THEN COALESCE(p.unallocated_paise, 0)
                ELSE COALESCE(p.txn_amount, 0) - p.refunded_txn - (SELECT COALESCE(sum(a.allocated_txn), 0)::bigint FROM public.purchase_payment_allocations a
                                                                    WHERE a.purchase_payment_id = p.id AND NOT COALESCE(a.is_voided, false)) END,
           COALESCE(p.unallocated_paise, 0)
      FROM public.purchase_payments p WHERE p.id = p_id AND p.firm_id = p_firm AND p.client_id = p_client FOR NO KEY UPDATE;
  ELSIF p_kind = 'credit_note' THEN
    RETURN QUERY SELECT n.id, n.credit_note_no, n.customer_id, n.credit_note_date, n.status IS DISTINCT FROM 'issued' OR n.deleted_at IS NOT NULL,
           upper(COALESCE(n.txn_currency, 'INR'))::text,
           CASE WHEN COALESCE(n.txn_currency, 'INR') = 'INR' THEN n.left_paise ELSE COALESCE(n.txn_total, 0) - n.applied_txn END, n.left_paise
      FROM public.credit_notes n WHERE n.id = p_id AND n.firm_id = p_firm AND n.client_id = p_client FOR NO KEY UPDATE;
  ELSIF p_kind = 'debit_note' THEN
    RETURN QUERY SELECT n.id, n.debit_note_no, n.vendor_id, n.debit_note_date, n.status IS DISTINCT FROM 'issued' OR n.deleted_at IS NOT NULL,
           upper(COALESCE(n.txn_currency, 'INR'))::text,
           CASE WHEN COALESCE(n.txn_currency, 'INR') = 'INR' THEN n.left_paise ELSE COALESCE(n.txn_total, 0) - n.applied_txn END, n.left_paise
      FROM public.debit_notes n WHERE n.id = p_id AND n.firm_id = p_firm AND n.client_id = p_client FOR NO KEY UPDATE;
  ELSE
    RAISE EXCEPTION 'lock_a_partys_credit: % is not a kind of credit', p_kind;
  END IF;
END $function$;

-- Takes this much out of a credit, or puts it back where the amounts are below nil. A refund's money leaves a receipt or a payment for good and is counted on it (`p_refund`); an
-- application's is counted by its allocation row.
CREATE OR REPLACE FUNCTION public.move_a_partys_credit(p_kind text, p_id uuid, p_ccy text, p_txn bigint, p_carried bigint, p_refund boolean)
 RETURNS void
 LANGUAGE plpgsql
 SET search_path TO public, pg_temp
AS $function$
DECLARE
  v_txn bigint := CASE WHEN p_ccy = 'INR' THEN 0 ELSE p_txn END;
BEGIN
  IF p_kind = 'receipt' THEN
    UPDATE public.receipts SET unallocated_paise = unallocated_paise - p_carried, updated_at = now(),
           refunded_paise = refunded_paise + CASE WHEN p_refund THEN p_carried ELSE 0 END, refunded_txn = refunded_txn + CASE WHEN p_refund THEN v_txn ELSE 0 END WHERE id = p_id;
  ELSIF p_kind = 'payment' THEN
    UPDATE public.purchase_payments SET unallocated_paise = unallocated_paise - p_carried, updated_at = now(),
           refunded_paise = refunded_paise + CASE WHEN p_refund THEN p_carried ELSE 0 END, refunded_txn = refunded_txn + CASE WHEN p_refund THEN v_txn ELSE 0 END WHERE id = p_id;
  ELSIF p_kind = 'credit_note' THEN
    UPDATE public.credit_notes SET applied_paise = applied_paise + p_carried, applied_txn = applied_txn + v_txn WHERE id = p_id;
  ELSE
    UPDATE public.debit_notes SET applied_paise = applied_paise + p_carried, applied_txn = applied_txn + v_txn WHERE id = p_id;
  END IF;
END $function$;

CREATE OR REPLACE FUNCTION public.refund_party_credit_atomic(p_refund jsonb, p_journal_entry jsonb, p_journal_lines jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO public, pg_temp
AS $function$
DECLARE
  v_id       uuid := NULLIF(p_refund->>'id', '')::uuid;
  v_firm     uuid := NULLIF(p_refund->>'firm_id', '')::uuid;
  v_client   uuid := NULLIF(p_refund->>'client_id', '')::uuid;
  v_customer uuid := NULLIF(p_refund->>'customer_id', '')::uuid;
  v_vendor   uuid := NULLIF(p_refund->>'vendor_id', '')::uuid;
  v_on       date := NULLIF(p_refund->>'refund_date', '')::date;
  v_ccy      text := upper(COALESCE(NULLIF(btrim(p_refund->>'txn_currency'), ''), 'INR'));
  v_amount   bigint := (p_refund->>'amount_paise')::bigint;
  v_row      jsonb;
  v_credit   record;
  v_txn      bigint;
  v_carried  bigint;
  v_all_txn  bigint := 0;
  v_all      bigint := 0;
  v_moved    bigint;
  v_entry    uuid;
  v_reason   text;
BEGIN
  IF v_id IS NULL OR v_on IS NULL OR (v_customer IS NULL) = (v_vendor IS NULL) THEN
    RAISE EXCEPTION 'refund_party_credit_atomic: say which refund, which day and whose it is';
  END IF;
  -- No signed-in caller holds EXECUTE (below); a grant restored by hand would meet this check first.
  PERFORM public.assert_caller_acts_for('refund_party_credit_atomic', v_firm, v_client, '[["accounting","write","Executive"]]'::jsonb);
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'refund_party_credit_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_refund->>'audit_actor', p_refund->>'created_by', v_firm);
  v_reason := public.period_closure_reason(v_firm, v_client, v_on);
  IF v_reason IS NOT NULL THEN
    RAISE EXCEPTION '%', v_reason;
  END IF;

  -- 1. The credits, each once, locked in one order.
  IF COALESCE(jsonb_array_length(p_refund->'credits'), 0) = 0
     OR (SELECT count(DISTINCT (x->>'kind', x->>'id')) FROM jsonb_array_elements(p_refund->'credits') AS x) <> jsonb_array_length(p_refund->'credits') THEN
    RAISE EXCEPTION 'refund_party_credit_atomic: say which credits are paid back, each once';
  END IF;
  FOR v_row IN SELECT x FROM jsonb_array_elements(p_refund->'credits') AS x ORDER BY x->>'kind', (x->>'id')::uuid LOOP
    IF (v_row->>'kind') NOT IN ('receipt', 'credit_note') AND v_customer IS NOT NULL OR (v_row->>'kind') NOT IN ('payment', 'debit_note') AND v_vendor IS NOT NULL THEN
      RAISE EXCEPTION 'refund_party_credit_atomic: a % is not a credit of this kind of party', v_row->>'kind';
    END IF;
    SELECT * INTO v_credit FROM public.lock_a_partys_credit(v_row->>'kind', (v_row->>'id')::uuid, v_firm, v_client);
    IF v_credit.id IS NULL OR v_credit.party IS DISTINCT FROM COALESCE(v_customer, v_vendor) THEN
      RAISE EXCEPTION 'refund_party_credit_atomic: % % is not this party''s', v_row->>'kind', v_row->>'id' USING ERRCODE = '42501';
    END IF;
    IF v_credit.gone OR v_credit.ccy <> v_ccy OR v_on < v_credit.on_date THEN
      RAISE EXCEPTION 'refund_party_credit_atomic: % (%, %) cannot be paid back in % on %', v_credit.doc_no, v_credit.ccy, v_credit.on_date, v_ccy, v_on;
    END IF;
    -- VP001 is `settle_payment_atomic`'s state for "what you read has moved: prepare it again" (migration 784).
    IF v_credit.left_txn IS DISTINCT FROM (v_row->>'expect_left_txn')::bigint OR v_credit.carried_paise IS DISTINCT FROM (v_row->>'expect_carried_paise')::bigint THEN
      RAISE EXCEPTION 'refund_party_credit_atomic: % changed while this was being prepared', v_credit.doc_no USING ERRCODE = 'VP001';
    END IF;
    v_txn := (v_row->>'txn')::bigint; v_carried := (v_row->>'carried_paise')::bigint;
    -- the last of the money takes the last of the rupees, nothing takes more than is there, and rupees are worth themselves
    IF v_txn IS NULL OR v_carried IS NULL OR v_txn <= 0 OR v_carried < 0 OR v_txn > v_credit.left_txn OR v_carried > v_credit.carried_paise
       OR (v_txn = v_credit.left_txn AND v_carried <> v_credit.carried_paise) OR (v_ccy = 'INR' AND v_txn <> v_carried) THEN
      RAISE EXCEPTION 'refund_party_credit_atomic: % of % carried at % is paid back and % carried at % is left of it', v_txn, v_credit.doc_no, v_carried, v_credit.left_txn, v_credit.carried_paise;
    END IF;
    PERFORM public.move_a_partys_credit(v_row->>'kind', v_credit.id, v_ccy, v_txn, v_carried, true);
    v_all_txn := v_all_txn + v_txn; v_all := v_all + v_carried;
  END LOOP;
  IF v_all_txn IS DISTINCT FROM (p_refund->>'txn_amount')::bigint OR v_all <= 0 OR v_amount IS NULL OR v_amount <= 0 OR (v_ccy = 'INR' AND v_amount <> v_all) THEN
    RAISE EXCEPTION 'refund_party_credit_atomic: the credits add up to % carried at % and the refund says % for %', v_all_txn, v_all, p_refund->>'txn_amount', v_amount;
  END IF;

  -- 2. The entry: this client's, this day's, this refund's, and it moves this party by exactly what was given back.
  IF p_journal_entry IS NULL OR (p_journal_entry->>'firm_id')::uuid IS DISTINCT FROM v_firm OR (p_journal_entry->>'client_id')::uuid IS DISTINCT FROM v_client
     OR (p_journal_entry->>'entry_date')::date IS DISTINCT FROM v_on OR p_journal_entry->>'source_type' IS DISTINCT FROM 'party_refund'
     OR (p_journal_entry->>'source_id')::uuid IS DISTINCT FROM v_id THEN
    RAISE EXCEPTION 'refund_party_credit_atomic: the entry is not of this client, this day and this refund' USING ERRCODE = '42501';
  END IF;
  SELECT COALESCE(sum(CASE WHEN v_customer IS NOT NULL THEN COALESCE((l->>'debit_paise')::bigint, 0) - COALESCE((l->>'credit_paise')::bigint, 0)
                           ELSE COALESCE((l->>'credit_paise')::bigint, 0) - COALESCE((l->>'debit_paise')::bigint, 0) END), 0)
    INTO v_moved FROM jsonb_array_elements(p_journal_lines) AS l
   WHERE NULLIF(l->>'customer_id', '')::uuid IS NOT DISTINCT FROM v_customer AND NULLIF(l->>'vendor_id', '')::uuid IS NOT DISTINCT FROM v_vendor;
  IF v_moved <> v_all THEN
    RAISE EXCEPTION 'refund_party_credit_atomic: the entry moves the party by % and % was given back', v_moved, v_all;
  END IF;
  v_entry := public.post_journal_atomic(p_journal_entry, p_journal_lines);

  -- 3. The refund and what it paid back.
  INSERT INTO public.party_refunds (id, firm_id, client_id, customer_id, vendor_id, refund_no, refund_date, txn_currency, exchange_rate, txn_amount, carried_paise, amount_paise,
                                    payment_mode, bank_account_id, reference_no, notes, journal_entry_id, created_by)
  VALUES (v_id, v_firm, v_client, v_customer, v_vendor, p_refund->>'refund_no', v_on, v_ccy, COALESCE(NULLIF(p_refund->>'exchange_rate', '')::numeric, 1), v_all_txn, v_all, v_amount,
          COALESCE(NULLIF(p_refund->>'payment_mode', ''), 'bank'), NULLIF(p_refund->>'bank_account_id', '')::uuid, NULLIF(p_refund->>'reference_no', ''), NULLIF(p_refund->>'notes', ''),
          v_entry, NULLIF(p_refund->>'created_by', '')::uuid);
  INSERT INTO public.party_refund_lines (refund_id, receipt_id, credit_note_id, purchase_payment_id, debit_note_id, txn_amount, carried_paise)
  SELECT v_id, CASE x->>'kind' WHEN 'receipt' THEN (x->>'id')::uuid END, CASE x->>'kind' WHEN 'credit_note' THEN (x->>'id')::uuid END,
         CASE x->>'kind' WHEN 'payment' THEN (x->>'id')::uuid END, CASE x->>'kind' WHEN 'debit_note' THEN (x->>'id')::uuid END, (x->>'txn')::bigint, (x->>'carried_paise')::bigint
    FROM jsonb_array_elements(p_refund->'credits') AS x;
  IF v_amount <> v_all THEN
    -- a gain above nil: a customer's money sent back for less than it was carried at, a supplier's received back for more
    INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by)
    VALUES (v_firm, v_client, 'realized', 'party_refund', v_id, v_ccy, NULL, NULLIF(p_refund->>'exchange_rate', '')::numeric,
            CASE WHEN v_customer IS NOT NULL THEN v_all - v_amount ELSE v_amount - v_all END, v_entry, 'refund', NULLIF(p_refund->>'created_by', '')::uuid);
  END IF;
  RETURN jsonb_build_object('refund_id', v_id, 'journal_entry_id', v_entry);
END $function$;

CREATE OR REPLACE FUNCTION public.reverse_party_refund_atomic(p_undo jsonb, p_journal_entry jsonb, p_journal_lines jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO public, pg_temp
AS $function$
DECLARE
  v_id     uuid := NULLIF(p_undo->>'id', '')::uuid;
  v_firm   uuid := NULLIF(p_undo->>'firm_id', '')::uuid;
  v_client uuid := NULLIF(p_undo->>'client_id', '')::uuid;
  v_on     date := NULLIF(p_undo->>'reversed_on', '')::date;
  v_refund public.party_refunds;
  v_line   record;
  v_credit record;
  v_entry  uuid;
  v_reason text;
BEGIN
  IF v_id IS NULL OR v_on IS NULL THEN
    RAISE EXCEPTION 'reverse_party_refund_atomic: say which refund and which day';
  END IF;
  -- No signed-in caller holds EXECUTE (below); a grant restored by hand would meet this check first.
  PERFORM public.assert_caller_acts_for('reverse_party_refund_atomic', v_firm, v_client, '[["accounting","write","Executive"]]'::jsonb);
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'reverse_party_refund_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_undo->>'audit_actor', p_undo->>'created_by', v_firm);
  v_reason := public.period_closure_reason(v_firm, v_client, v_on);
  IF v_reason IS NOT NULL THEN
    RAISE EXCEPTION '%', v_reason;
  END IF;

  SELECT * INTO v_refund FROM public.party_refunds r WHERE r.id = v_id AND r.firm_id = v_firm AND r.client_id = v_client FOR UPDATE;
  IF v_refund.id IS NULL THEN
    RAISE EXCEPTION 'reverse_party_refund_atomic: refund % is not part of this client''s books', v_id USING ERRCODE = '42501';
  END IF;
  IF v_refund.is_reversed THEN
    RAISE EXCEPTION 'reverse_party_refund_atomic: refund % has been reversed already', v_refund.refund_no USING ERRCODE = '55000';
  END IF;
  IF v_on < v_refund.refund_date OR (p_journal_entry->>'firm_id')::uuid IS DISTINCT FROM v_firm OR (p_journal_entry->>'client_id')::uuid IS DISTINCT FROM v_client
     OR (p_journal_entry->>'entry_date')::date IS DISTINCT FROM v_on OR (p_journal_entry->>'reversal_of')::uuid IS DISTINCT FROM v_refund.journal_entry_id
     OR (p_journal_entry->>'source_id')::uuid IS DISTINCT FROM v_id THEN
    RAISE EXCEPTION 'reverse_party_refund_atomic: the entry does not reverse refund % on %', v_refund.refund_no, v_on USING ERRCODE = '42501';
  END IF;
  FOR v_line IN SELECT l.*, CASE WHEN l.receipt_id IS NOT NULL THEN 'receipt' WHEN l.credit_note_id IS NOT NULL THEN 'credit_note'
                                 WHEN l.purchase_payment_id IS NOT NULL THEN 'payment' ELSE 'debit_note' END AS kind,
                       COALESCE(l.receipt_id, l.credit_note_id, l.purchase_payment_id, l.debit_note_id) AS credit_id
                  FROM public.party_refund_lines l WHERE l.refund_id = v_id ORDER BY kind, credit_id LOOP
    SELECT * INTO v_credit FROM public.lock_a_partys_credit(v_line.kind, v_line.credit_id, v_firm, v_client);
    IF v_credit.id IS NULL OR v_credit.gone THEN
      RAISE EXCEPTION 'reverse_party_refund_atomic: what refund % paid back is no longer there to give back to', v_refund.refund_no;
    END IF;
    PERFORM public.move_a_partys_credit(v_line.kind, v_line.credit_id, v_refund.txn_currency, -v_line.txn_amount, -v_line.carried_paise, true);
  END LOOP;
  v_entry := public.post_journal_atomic(p_journal_entry, p_journal_lines);
  UPDATE public.party_refunds SET is_reversed = true, reversed_on = v_on, reversal_entry_id = v_entry WHERE id = v_id;
  INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by)
  SELECT f.firm_id, f.client_id, f.kind, f.document_type, f.document_id, f.currency, f.original_rate, f.settlement_rate, -f.base_delta_paise, v_entry, f.rate_source, NULLIF(p_undo->>'created_by', '')::uuid
    FROM public.fx_adjustments f WHERE f.firm_id = v_firm AND f.document_type = 'party_refund' AND f.document_id = v_id AND f.kind = 'realized';
  RETURN jsonb_build_object('refund_id', v_id, 'journal_entry_id', v_entry);
END $function$;

CREATE OR REPLACE FUNCTION public.take_back_application_atomic(p_undo jsonb, p_journal_entry jsonb, p_journal_lines jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO public, pg_temp
AS $function$
DECLARE
  v_kind   text := p_undo->>'kind';
  v_id     uuid := NULLIF(p_undo->>'allocation_id', '')::uuid;
  v_firm   uuid := NULLIF(p_undo->>'firm_id', '')::uuid;
  v_client uuid := NULLIF(p_undo->>'client_id', '')::uuid;
  v_on     date := NULLIF(p_undo->>'taken_back_on', '')::date;
  v_a      record;
  v_credit record;
  v_doc    record;
  v_entry  uuid;
  v_status text;
  v_type   text;
  v_reason text;
BEGIN
  IF v_kind IS NULL OR v_kind NOT IN ('payment', 'receipt', 'credit_note', 'debit_note') OR v_id IS NULL OR v_on IS NULL THEN
    RAISE EXCEPTION 'take_back_application_atomic: say which application and which day';
  END IF;
  -- No signed-in caller holds EXECUTE (below); a grant restored by hand would meet this check first.
  PERFORM public.assert_caller_acts_for('take_back_application_atomic', v_firm, v_client, '[["accounting","write","Executive"]]'::jsonb);
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'take_back_application_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_undo->>'audit_actor', p_undo->>'created_by', v_firm);
  v_reason := public.period_closure_reason(v_firm, v_client, v_on);
  IF v_reason IS NOT NULL THEN
    RAISE EXCEPTION '%', v_reason;
  END IF;

  -- 1. The application, its credit locked first and its document second, as applying it locks them.
  IF v_kind = 'receipt' THEN
    SELECT a.id, a.receipt_id AS credit_id, a.sales_invoice_id AS document_id, a.allocated_paise, a.allocated_txn, a.advance_paise, a.applied_on, a.taken_back_on, a.fx_entry_id, a.is_voided AS voided
      INTO v_a FROM public.receipt_allocations a WHERE a.id = v_id;
  ELSIF v_kind = 'payment' THEN
    SELECT a.id, a.purchase_payment_id AS credit_id, a.purchase_bill_id AS document_id, a.allocated_paise, a.allocated_txn, a.advance_paise, a.applied_on, a.taken_back_on, a.fx_entry_id, a.is_voided AS voided
      INTO v_a FROM public.purchase_payment_allocations a WHERE a.id = v_id;
  ELSIF v_kind = 'credit_note' THEN
    SELECT a.id, a.credit_note_id AS credit_id, a.sales_invoice_id AS document_id, a.allocated_paise, a.allocated_txn, a.advance_paise, a.applied_on, a.taken_back_on, a.fx_entry_id, false AS voided
      INTO v_a FROM public.credit_note_allocations a WHERE a.id = v_id AND a.firm_id = v_firm;
  ELSE
    SELECT a.id, a.debit_note_id AS credit_id, a.purchase_bill_id AS document_id, a.allocated_paise, a.allocated_txn, a.advance_paise, a.applied_on, a.taken_back_on, a.fx_entry_id, false AS voided
      INTO v_a FROM public.debit_note_allocations a WHERE a.id = v_id AND a.firm_id = v_firm;
  END IF;
  IF v_a.id IS NULL THEN
    RAISE EXCEPTION 'take_back_application_atomic: application % is not part of this client''s books', v_id USING ERRCODE = '42501';
  END IF;
  SELECT * INTO v_credit FROM public.lock_a_partys_credit(v_kind, v_a.credit_id, v_firm, v_client);
  IF v_credit.id IS NULL THEN
    RAISE EXCEPTION 'take_back_application_atomic: application % is not part of this client''s books', v_id USING ERRCODE = '42501';
  END IF;
  -- asked again under the lock: another request may have taken it back since
  IF v_kind = 'receipt' THEN SELECT a.taken_back_on, a.is_voided INTO v_a.taken_back_on, v_a.voided FROM public.receipt_allocations a WHERE a.id = v_id;
  ELSIF v_kind = 'payment' THEN SELECT a.taken_back_on, a.is_voided INTO v_a.taken_back_on, v_a.voided FROM public.purchase_payment_allocations a WHERE a.id = v_id;
  ELSIF v_kind = 'credit_note' THEN SELECT a.taken_back_on INTO v_a.taken_back_on FROM public.credit_note_allocations a WHERE a.id = v_id;
  ELSE SELECT a.taken_back_on INTO v_a.taken_back_on FROM public.debit_note_allocations a WHERE a.id = v_id; END IF;
  IF v_a.applied_on IS NULL OR v_a.advance_paise IS NULL THEN
    RAISE EXCEPTION 'take_back_application_atomic: this is part of how % was recorded and was not applied later', v_credit.doc_no;
  END IF;
  IF v_a.taken_back_on IS NOT NULL OR COALESCE(v_a.voided, false) OR v_credit.gone THEN
    RAISE EXCEPTION 'take_back_application_atomic: this application of % has been undone already', v_credit.doc_no USING ERRCODE = '55000';
  END IF;
  IF v_on < v_a.applied_on THEN
    RAISE EXCEPTION 'take_back_application_atomic: it was applied on % and cannot be taken back on %', v_a.applied_on, v_on;
  END IF;

  -- 2. The document gives back what it took.
  IF v_kind IN ('payment', 'debit_note') THEN
    SELECT b.id, b.bill_no AS doc_no, b.status, COALESCE(b.paid_paise, 0) AS paid, COALESCE(b.paid_txn, 0) AS paid_txn INTO v_doc
      FROM public.purchase_bills b WHERE b.id = v_a.document_id AND b.firm_id = v_firm AND b.client_id = v_client FOR NO KEY UPDATE;
  ELSE
    SELECT i.id, i.invoice_no AS doc_no, i.status, COALESCE(i.paid_paise, 0) AS paid, COALESCE(i.paid_txn, 0) AS paid_txn INTO v_doc
      FROM public.client_sales_invoices i WHERE i.id = v_a.document_id AND i.firm_id = v_firm AND i.client_id = v_client FOR NO KEY UPDATE;
  END IF;
  IF v_doc.id IS NULL OR v_doc.status IN ('draft', 'cancelled') OR v_doc.paid < v_a.allocated_paise OR v_doc.paid_txn < (CASE WHEN v_credit.ccy = 'INR' THEN 0 ELSE COALESCE(v_a.allocated_txn, 0) END) THEN
    RAISE EXCEPTION 'take_back_application_atomic: % no longer holds what was applied to it', COALESCE(v_doc.doc_no, 'the document') USING ERRCODE = '55000';
  END IF;
  v_status := CASE WHEN v_doc.paid - v_a.allocated_paise > 0 THEN 'partially_paid' WHEN v_kind IN ('payment', 'debit_note') THEN 'received' ELSE 'issued' END;
  IF v_kind IN ('payment', 'debit_note') THEN
    UPDATE public.purchase_bills SET paid_paise = v_doc.paid - v_a.allocated_paise, paid_txn = v_doc.paid_txn - CASE WHEN v_credit.ccy = 'INR' THEN 0 ELSE COALESCE(v_a.allocated_txn, 0) END,
           status = v_status, updated_at = now() WHERE id = v_doc.id;
  ELSE
    UPDATE public.client_sales_invoices SET paid_paise = v_doc.paid - v_a.allocated_paise, paid_txn = v_doc.paid_txn - CASE WHEN v_credit.ccy = 'INR' THEN 0 ELSE COALESCE(v_a.allocated_txn, 0) END,
           status = v_status, updated_at = now() WHERE id = v_doc.id;
  END IF;

  -- 3. The exchange difference, the other way: an entry of its own, because the entry that recognised it may have been for several documents.
  IF v_a.advance_paise <> v_a.allocated_paise THEN
    IF p_journal_entry IS NULL OR jsonb_typeof(p_journal_entry) <> 'object' OR (p_journal_entry->>'firm_id')::uuid IS DISTINCT FROM v_firm
       OR (p_journal_entry->>'client_id')::uuid IS DISTINCT FROM v_client OR (p_journal_entry->>'entry_date')::date IS DISTINCT FROM v_on
       OR (p_journal_entry->>'source_id')::uuid IS DISTINCT FROM v_a.credit_id
       OR (SELECT COALESCE(sum((l->>'debit_paise')::bigint), 0) FROM jsonb_array_elements(p_journal_lines) AS l) <> abs(v_a.advance_paise - v_a.allocated_paise) THEN
      RAISE EXCEPTION 'take_back_application_atomic: the entry does not undo the exchange difference of this application' USING ERRCODE = '42501';
    END IF;
    v_entry := public.post_journal_atomic(p_journal_entry, p_journal_lines);
    v_type := CASE v_kind WHEN 'payment' THEN 'purchase_payment_allocation' WHEN 'receipt' THEN 'receipt_allocation' WHEN 'credit_note' THEN 'credit_note_allocation' ELSE 'debit_note_allocation' END;
    INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by)
    SELECT f.firm_id, f.client_id, f.kind, f.document_type, f.document_id, f.currency, f.original_rate, f.settlement_rate, -f.base_delta_paise, v_entry, f.rate_source, NULLIF(p_undo->>'created_by', '')::uuid
      FROM public.fx_adjustments f WHERE f.firm_id = v_firm AND f.document_type = v_type AND f.document_id = v_id AND f.kind = 'realized';
  END IF;

  -- 4. The application says when it was undone, and the credit has its money again.
  IF v_kind = 'receipt' THEN UPDATE public.receipt_allocations SET taken_back_on = v_on, take_back_entry_id = v_entry, is_voided = true WHERE id = v_id;
  ELSIF v_kind = 'payment' THEN UPDATE public.purchase_payment_allocations SET taken_back_on = v_on, take_back_entry_id = v_entry, is_voided = true WHERE id = v_id;
  ELSIF v_kind = 'credit_note' THEN UPDATE public.credit_note_allocations SET taken_back_on = v_on, take_back_entry_id = v_entry WHERE id = v_id;
  ELSE UPDATE public.debit_note_allocations SET taken_back_on = v_on, take_back_entry_id = v_entry WHERE id = v_id; END IF;
  PERFORM public.move_a_partys_credit(v_kind, v_a.credit_id, v_credit.ccy, -COALESCE(v_a.allocated_txn, v_a.advance_paise), -v_a.advance_paise, false);
  RETURN jsonb_build_object('allocation_id', v_id, 'journal_entry_id', v_entry, 'document_id', v_doc.id, 'document_no', v_doc.doc_no, 'new_status', v_status);
END $function$;

REVOKE ALL ON FUNCTION public.lock_a_partys_credit(text, uuid, uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.lock_a_partys_credit(text, uuid, uuid, uuid) TO service_role;
REVOKE ALL ON FUNCTION public.move_a_partys_credit(text, uuid, text, bigint, bigint, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.move_a_partys_credit(text, uuid, text, bigint, bigint, boolean) TO service_role;
REVOKE ALL ON FUNCTION public.refund_party_credit_atomic(jsonb, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.refund_party_credit_atomic(jsonb, jsonb, jsonb) TO service_role;
REVOKE ALL ON FUNCTION public.reverse_party_refund_atomic(jsonb, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.reverse_party_refund_atomic(jsonb, jsonb, jsonb) TO service_role;
REVOKE ALL ON FUNCTION public.take_back_application_atomic(jsonb, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.take_back_application_atomic(jsonb, jsonb, jsonb) TO service_role;

-- The bank screen kept an overpayment here until this change (POST-A-970), and that was the one thing a Reviewer's work read. Nothing of theirs reads it now.
DROP POLICY IF EXISTS party_credit_balances_read_tier ON public.party_credit_balances;
CREATE POLICY party_credit_balances_read_tier ON public.party_credit_balances AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

-- ── restated from their last definitions ──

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
             WHEN COALESCE(je.source_type, '') NOT IN ('manual', 'gst_tds', 'party_refund') THEN 'only a manual journal, tax deducted under GST or a refund names a party on its lines'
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
                 -- So does money paid back to them (migration 1007).
                 WHEN 'party_refund'     THEN l.named_customer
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
                 WHEN 'party_refund'         THEN l.named_vendor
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
                          WHERE ra.receipt_id = r.id AND ra.taken_back_on IS NULL), 0)
             + COALESCE(r.unallocated_paise, 0) + r.refunded_paise,
               upper(COALESCE(r.txn_currency, 'INR')),
               COALESCE(r.txn_amount,
                        COALESCE((SELECT SUM(COALESCE(ra.advance_paise, ra.allocated_paise, 0))
                                    FROM public.receipt_allocations ra
                                   WHERE ra.receipt_id = r.id AND ra.taken_back_on IS NULL), 0)
                      + COALESCE(r.unallocated_paise, 0) + r.refunded_paise)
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
        -- and one taken back: the same difference the other way, on the day it was (migration 1007).
        SELECT ra.taken_back_on, GREATEST(ra.allocated_paise - ra.advance_paise, 0), GREATEST(ra.advance_paise - ra.allocated_paise, 0),
               upper(COALESCE(r.txn_currency, 'INR')), 0::bigint
          FROM public.receipt_allocations ra
          JOIN public.receipts r ON r.id = ra.receipt_id
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND NOT COALESCE(r.is_reversed, false)
           AND ra.taken_back_on IS NOT NULL AND ra.advance_paise <> ra.allocated_paise
           AND ra.taken_back_on < p_before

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
        -- and one taken back: the same difference the other way, on the day it was (migration 1007).
        SELECT pa.taken_back_on, GREATEST(pa.advance_paise - pa.allocated_paise, 0), GREATEST(pa.allocated_paise - pa.advance_paise, 0),
               upper(COALESCE(p.txn_currency, 'INR')), 0::bigint
          FROM public.purchase_payment_allocations pa
          JOIN public.purchase_payments p ON p.id = pa.purchase_payment_id
         WHERE p_kind = 'vendor'
           AND p.firm_id = p_firm AND p.client_id = p_client AND p.vendor_id = p_party
           AND NOT COALESCE(p.is_reversed, false)
           AND pa.taken_back_on IS NOT NULL AND pa.advance_paise <> pa.allocated_paise
           AND pa.taken_back_on < p_before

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
           p.purchase_bill_id AS named, p.refunded_txn AS used
      INTO v_advance FROM public.purchase_payments p
     WHERE p.id = v_paid_id AND p.firm_id = v_firm AND p.client_id = v_client FOR NO KEY UPDATE;
    -- what was paid back of it is gone from it as well (migration 1007)
    SELECT COALESCE(sum(a.allocated_txn), 0) + v_advance.used INTO v_applied FROM public.purchase_payment_allocations a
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
           NULL::uuid AS named, r.refunded_txn AS used
      INTO v_advance FROM public.receipts r
     WHERE r.id = v_paid_id AND r.firm_id = v_firm AND r.client_id = v_client FOR NO KEY UPDATE;
    SELECT COALESCE(sum(a.allocated_txn), 0) + v_advance.used INTO v_applied FROM public.receipt_allocations a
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

COMMIT;
