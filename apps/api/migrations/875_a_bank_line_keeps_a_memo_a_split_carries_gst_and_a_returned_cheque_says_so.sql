-- 875: a bank line keeps the CA's memo, each part of a split carries its own GST, a cheque held carries the tax the customer withheld,
-- and a receipt or a payment undone because its cheque came back says so.
--
-- Banking items POST-B-229, POST-B-230 and POST-B-234 (the owner's decisions of 30-11-2026 and 1-12-2026).
--
--   * `bank_transactions.memo`: the CA's own words about a line, beside the bank's, and `memo_is_narration`: whether the voucher takes
--     them instead of "Bank: <the statement's words>".
--   * `bank_transaction_splits.gst_*`: the GST inside ONE part of a line split across ledgers. `bank_transactions.gst_rate_bps` is the
--     rate inside the whole line, so a split with rates cannot use it; `gst_by_leg` says the posted line's GST is on its parts, which is
--     where the return builder then reads it. A part's facts obey the rules a whole line's obey (migrations 382 and 857).
--   * `post_dated_cheques.tds_paise`: the tax a customer withheld from what the cheque pays, for the receipt the cheque becomes.
--   * `cheque_returned_on` and `cheque_return_reason` on receipts and purchase_payments. The receipt is undone by the ordinary reversal,
--     dated the day the bank returned the cheque. These say WHY, and they matter to the bank: a receipt undone as a mistake never moved
--     the bank, while a returned cheque went in on one day and out on another, so the statement carries two lines for it and each is tied
--     to its own entry. `bank_transactions.cheque_returned_on` says the same of a line that was posted straight from the statement and
--     has no receipt or payment behind it.
--
--   * The rates a bank line, a matching rule and an asset's sale may carry gain 3% and 40% (Notification 9/2025-Central Tax (Rate)).
--
-- `replace_bank_transaction_splits` is restated from migration 256, its only definition, with the new fields and nothing else changed.
BEGIN;

-- 1. The memo
ALTER TABLE public.bank_transactions
  ADD COLUMN IF NOT EXISTS memo TEXT,
  ADD COLUMN IF NOT EXISTS memo_is_narration BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS gst_by_leg BOOLEAN NOT NULL DEFAULT false;

ALTER TABLE public.bank_transactions DROP CONSTRAINT IF EXISTS bank_transactions_memo_check;
ALTER TABLE public.bank_transactions ADD CONSTRAINT bank_transactions_memo_check
  CHECK ((memo IS NULL OR (btrim(memo) <> '' AND char_length(memo) <= 500)) AND (NOT memo_is_narration OR memo IS NOT NULL)) NOT VALID;
ALTER TABLE public.bank_transactions VALIDATE CONSTRAINT bank_transactions_memo_check;

-- A line's GST is on the line or on its parts, never on both: the return would count it twice.
ALTER TABLE public.bank_transactions DROP CONSTRAINT IF EXISTS bank_transactions_gst_by_leg_check;
ALTER TABLE public.bank_transactions ADD CONSTRAINT bank_transactions_gst_by_leg_check
  CHECK (NOT gst_by_leg OR (gst_rate_bps IS NULL AND posted_journal_id IS NOT NULL)) NOT VALID;
ALTER TABLE public.bank_transactions VALIDATE CONSTRAINT bank_transactions_gst_by_leg_check;

CREATE INDEX IF NOT EXISTS idx_bank_txn_gst_by_leg ON public.bank_transactions (client_id, transaction_date) WHERE gst_by_leg;

COMMENT ON COLUMN public.bank_transactions.memo IS
  'The CA''s own words about this line, kept beside the bank''s. Migration 875, POST-B-229.';
COMMENT ON COLUMN public.bank_transactions.memo_is_narration IS
  'Whether the voucher this line posts takes the memo as its narration, in place of the statement''s words. Read when the line is '
  'posted; changing it later changes no posted entry. Migration 875, POST-B-229.';
COMMENT ON COLUMN public.bank_transactions.gst_by_leg IS
  'This posted line was split across ledgers and at least one part carries GST, recorded on bank_transaction_splits. The return '
  'builder reads the parts of such a line; gst_rate_bps stays NULL. Cleared when the posting is undone. Migration 875, POST-B-230.';

-- 2. GST on a part of a split
ALTER TABLE public.bank_transaction_splits
  ADD COLUMN IF NOT EXISTS gst_rate_bps INTEGER,
  ADD COLUMN IF NOT EXISTS gst_is_interstate BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS gst_credit_blocked_clause TEXT,
  ADD COLUMN IF NOT EXISTS gst_place_of_supply TEXT,
  ADD COLUMN IF NOT EXISTS gst_recipient_class TEXT;

ALTER TABLE public.bank_transaction_splits DROP CONSTRAINT IF EXISTS bank_transaction_splits_gst_rate_bps_check;
ALTER TABLE public.bank_transaction_splits ADD CONSTRAINT bank_transaction_splits_gst_rate_bps_check
  CHECK (gst_rate_bps IS NULL OR gst_rate_bps IN (0, 300, 500, 1200, 1800, 2800, 4000));
ALTER TABLE public.bank_transaction_splits DROP CONSTRAINT IF EXISTS bank_transaction_splits_gst_credit_blocked_clause_check;
ALTER TABLE public.bank_transaction_splits ADD CONSTRAINT bank_transaction_splits_gst_credit_blocked_clause_check
  CHECK (gst_credit_blocked_clause IS NULL OR (
    gst_credit_blocked_clause IN ('a', 'aa', 'ab', 'b_i', 'b_ii', 'b_iii', 'c', 'd', 'e', 'f', 'g', 'h', 'i')
    AND coalesce(gst_rate_bps, 0) > 0));
ALTER TABLE public.bank_transaction_splits DROP CONSTRAINT IF EXISTS bank_transaction_splits_table_3_2_check;
ALTER TABLE public.bank_transaction_splits ADD CONSTRAINT bank_transaction_splits_table_3_2_check
  CHECK ((gst_place_of_supply IS NULL AND gst_recipient_class IS NULL) OR (
    gst_place_of_supply IS NOT NULL AND gst_place_of_supply ~ '^[0-9]{2}$'
    AND gst_recipient_class IS NOT NULL AND gst_recipient_class IN ('unregistered', 'composition', 'uin')
    AND coalesce(gst_rate_bps, 0) > 0 AND gst_is_interstate AND gst_credit_blocked_clause IS NULL));

COMMENT ON COLUMN public.bank_transaction_splits.gst_rate_bps IS
  'The GST rate inside this part of the line, in basis points; NULL = nobody said, 0 = it carries none. The part''s amount includes the '
  'tax. Migration 875, POST-B-230.';
COMMENT ON COLUMN public.bank_transaction_splits.gst_credit_blocked_clause IS
  'The clause of CGST Act s.17(5) the CA says blocks this part''s credit, on money paid out only. Migration 875, POST-B-230.';
COMMENT ON COLUMN public.bank_transaction_splits.gst_place_of_supply IS
  'The two-digit state code of the place of supply of this part of money received: GSTR-3B Table 3.2, with gst_recipient_class. '
  'Migration 875, POST-B-230.';
COMMENT ON COLUMN public.bank_transaction_splits.gst_recipient_class IS
  'Whom this part of money received was supplied to, for GSTR-3B Table 3.2: unregistered, composition or uin. Migration 875, POST-B-230.';

CREATE OR REPLACE FUNCTION public.replace_bank_transaction_splits(
    p_firm_id  UUID,
    p_txn_id   UUID,
    p_splits   JSONB,           -- [{account_id, amount_paise, narration, and the gst_* columns of the table}, ...]
    p_actor_id UUID DEFAULT NULL
)
RETURNS SETOF public.bank_transaction_splits
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
DECLARE
    v_txn      public.bank_transactions%ROWTYPE;
    v_amount   BIGINT;
    v_total    BIGINT;
    v_count    INTEGER;
    v_bad      INTEGER;
BEGIN
    SELECT * INTO v_txn
      FROM public.bank_transactions
     WHERE id = p_txn_id AND firm_id = p_firm_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Bank transaction not found for this firm.'
            USING ERRCODE = 'no_data_found';
    END IF;

    -- The journal built from these splits is already posted and immutable
    -- (migration 251). Changing the splits under it would leave the ledger and
    -- its explanation disagreeing, with no trace of which is right.
    IF v_txn.posted_journal_id IS NOT NULL THEN
        RAISE EXCEPTION
            'This transaction already has a journal. Reverse it before changing '
            'how the amount is split.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;

    v_amount := GREATEST(COALESCE(v_txn.debit_paise, 0), COALESCE(v_txn.credit_paise, 0));
    IF v_amount <= 0 THEN
        RAISE EXCEPTION 'The transaction has no amount to split.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;

    DELETE FROM public.bank_transaction_splits WHERE bank_transaction_id = p_txn_id;

    -- Clearing the splits entirely is legitimate: it returns the transaction to
    -- an ordinary single-account posting.
    IF p_splits IS NULL OR jsonb_array_length(p_splits) = 0 THEN
        RETURN;
    END IF;

    SELECT count(*), coalesce(sum((e->>'amount_paise')::bigint), 0),
           count(*) FILTER (WHERE (e->>'amount_paise')::bigint <= 0)
      INTO v_count, v_total, v_bad
      FROM jsonb_array_elements(p_splits) e;

    IF v_bad > 0 THEN
        RAISE EXCEPTION
            'Every split must be a positive amount — they all move in the same '
            'direction as the bank line.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF v_count < 2 THEN
        RAISE EXCEPTION
            'A split needs at least two lines — for a single account, post it the '
            'ordinary way.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF v_total <> v_amount THEN
        RAISE EXCEPTION
            'The splits come to % paise but the transaction is % paise. Every '
            'paise the bank moved has to be accounted for.', v_total, v_amount
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    -- Credit is blocked on what was paid for, and Table 3.2 lists what was supplied (migration 857's rules for a whole line).
    IF coalesce(v_txn.debit_paise, 0) = 0 AND EXISTS (
        SELECT 1 FROM jsonb_array_elements(p_splits) e WHERE nullif(e->>'gst_credit_blocked_clause', '') IS NOT NULL) THEN
        RAISE EXCEPTION 'Only money paid out can have its credit blocked under section 17(5).'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF coalesce(v_txn.credit_paise, 0) = 0 AND EXISTS (
        SELECT 1 FROM jsonb_array_elements(p_splits) e WHERE nullif(e->>'gst_place_of_supply', '') IS NOT NULL) THEN
        RAISE EXCEPTION 'A place of supply is recorded only on money received.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;

    RETURN QUERY
    INSERT INTO public.bank_transaction_splits
        (firm_id, client_id, bank_transaction_id, account_id, amount_paise,
         narration, sequence_no, created_by, gst_rate_bps, gst_is_interstate, gst_credit_blocked_clause,
         gst_place_of_supply, gst_recipient_class)
    SELECT p_firm_id, v_txn.client_id, p_txn_id,
           (e->>'account_id')::uuid,
           (e->>'amount_paise')::bigint,
           nullif(btrim(coalesce(e->>'narration', '')), ''),
           (ord - 1)::int,
           p_actor_id,
           (e->>'gst_rate_bps')::int,
           coalesce((e->>'gst_is_interstate')::boolean, false),
           nullif(e->>'gst_credit_blocked_clause', ''),
           nullif(e->>'gst_place_of_supply', ''),
           nullif(e->>'gst_recipient_class', '')
      FROM jsonb_array_elements(p_splits) WITH ORDINALITY AS t(e, ord)
    RETURNING *;
END;
$$;

-- As migration 256 left it: SECURITY DEFINER, so the service role alone may call it.
REVOKE ALL ON FUNCTION public.replace_bank_transaction_splits(UUID, UUID, JSONB, UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.replace_bank_transaction_splits(UUID, UUID, JSONB, UUID) TO service_role;

-- 3. Tax the customer withheld from what a held cheque pays
-- The bank's list of rates gains 3% and 40%: Schedules IV and III of Notification 9/2025-Central Tax (Rate), with the State's equal half. A line, a
-- matching rule and an asset's sale read one list (domain/banking/charge_gst.ALLOWED_RATES_BPS).
ALTER TABLE public.bank_transactions DROP CONSTRAINT IF EXISTS bank_transactions_gst_rate_bps_check;
ALTER TABLE public.bank_transactions ADD CONSTRAINT bank_transactions_gst_rate_bps_check
  CHECK (gst_rate_bps IS NULL OR gst_rate_bps IN (0, 300, 500, 1200, 1800, 2800, 4000)) NOT VALID;
ALTER TABLE public.bank_transactions VALIDATE CONSTRAINT bank_transactions_gst_rate_bps_check;
ALTER TABLE public.bank_matching_rules DROP CONSTRAINT IF EXISTS bank_matching_rules_gst_rate_bps_check;
ALTER TABLE public.bank_matching_rules ADD CONSTRAINT bank_matching_rules_gst_rate_bps_check
  CHECK (suggested_gst_rate_bps IS NULL OR suggested_gst_rate_bps IN (0, 300, 500, 1200, 1800, 2800, 4000));
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_disposal_gst_rate_bps_check;
ALTER TABLE public.fixed_assets ADD CONSTRAINT fixed_assets_disposal_gst_rate_bps_check
  CHECK (disposal_gst_rate_bps IS NULL OR disposal_gst_rate_bps IN (0, 300, 500, 1200, 1800, 2800, 4000));

ALTER TABLE public.post_dated_cheques
  ADD COLUMN IF NOT EXISTS tds_paise BIGINT NOT NULL DEFAULT 0;
ALTER TABLE public.post_dated_cheques DROP CONSTRAINT IF EXISTS post_dated_cheques_tds_is_a_receipts;
ALTER TABLE public.post_dated_cheques ADD CONSTRAINT post_dated_cheques_tds_is_a_receipts
  CHECK (tds_paise >= 0 AND (tds_paise = 0 OR direction = 'received'));
COMMENT ON COLUMN public.post_dated_cheques.tds_paise IS
  'Income tax the customer withheld from what this cheque pays, in paise, credited on the receipt the cheque becomes (IT Act s.199). '
  'Received cheques only. Migration 875, POST-B-234.';

-- 4. A cheque that came back
ALTER TABLE public.receipts
  ADD COLUMN IF NOT EXISTS cheque_returned_on DATE,
  ADD COLUMN IF NOT EXISTS cheque_return_reason TEXT;
ALTER TABLE public.purchase_payments
  ADD COLUMN IF NOT EXISTS cheque_returned_on DATE,
  ADD COLUMN IF NOT EXISTS cheque_return_reason TEXT;
ALTER TABLE public.receipts DROP CONSTRAINT IF EXISTS receipts_a_return_reason_has_a_day;
ALTER TABLE public.receipts ADD CONSTRAINT receipts_a_return_reason_has_a_day
  CHECK (cheque_returned_on IS NOT NULL OR cheque_return_reason IS NULL) NOT VALID;
ALTER TABLE public.receipts VALIDATE CONSTRAINT receipts_a_return_reason_has_a_day;
ALTER TABLE public.purchase_payments DROP CONSTRAINT IF EXISTS purchase_payments_a_return_reason_has_a_day;
ALTER TABLE public.purchase_payments ADD CONSTRAINT purchase_payments_a_return_reason_has_a_day
  CHECK (cheque_returned_on IS NOT NULL OR cheque_return_reason IS NULL) NOT VALID;
ALTER TABLE public.purchase_payments VALIDATE CONSTRAINT purchase_payments_a_return_reason_has_a_day;
ALTER TABLE public.bank_transactions
  ADD COLUMN IF NOT EXISTS cheque_returned_on DATE;
ALTER TABLE public.bank_transactions DROP CONSTRAINT IF EXISTS bank_transactions_a_returned_cheque_is_posted;
ALTER TABLE public.bank_transactions ADD CONSTRAINT bank_transactions_a_returned_cheque_is_posted
  CHECK (cheque_returned_on IS NULL OR posted_journal_id IS NOT NULL) NOT VALID;
ALTER TABLE public.bank_transactions VALIDATE CONSTRAINT bank_transactions_a_returned_cheque_is_posted;
COMMENT ON COLUMN public.bank_transactions.cheque_returned_on IS
  'The day the bank returned the cheque this line banked or paid, where the line itself was posted (no receipt or payment document): its '
  'entry was reversed on that day and the line stays in the books. Migration 875, POST-B-234.';
COMMENT ON COLUMN public.receipts.cheque_returned_on IS
  'The day the bank returned the cheque this receipt recorded; the receipt was reversed on that day. NULL for a receipt that stands, '
  'and for one reversed for any other reason. Migration 875, POST-B-234.';
COMMENT ON COLUMN public.purchase_payments.cheque_returned_on IS
  'The day the bank returned the cheque this payment recorded; the payment was reversed on that day. NULL for a payment that stands, '
  'and for one reversed for any other reason. Migration 875, POST-B-234.';

COMMIT;
