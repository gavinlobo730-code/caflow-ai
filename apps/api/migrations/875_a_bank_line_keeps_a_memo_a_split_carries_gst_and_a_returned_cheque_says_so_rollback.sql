-- Rollback of 875. Refuses while a posted line's GST is on its parts: the return builder of the code before 875 reads none of them, so the
-- credit or the tax would silently leave the return. Undo those postings first. Everything else it drops is the CA's own note.
BEGIN;
DO $$
DECLARE v_n integer := 0;
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'bank_transactions'
                                                       AND column_name = 'gst_by_leg') THEN
    EXECUTE 'SELECT count(*) FROM public.bank_transactions WHERE gst_by_leg' INTO v_n;
  END IF;
  IF v_n > 0 THEN
    RAISE EXCEPTION '875 cannot be rolled back: % posted bank line(s) carry GST on the parts of a split.', v_n;
  END IF;
  SELECT (SELECT count(*) FROM public.bank_transactions WHERE gst_rate_bps IN (300, 4000))
       + (SELECT count(*) FROM public.bank_matching_rules WHERE suggested_gst_rate_bps IN (300, 4000))
       + (SELECT count(*) FROM public.fixed_assets WHERE disposal_gst_rate_bps IN (300, 4000)) INTO v_n;
  IF v_n > 0 THEN
    RAISE EXCEPTION '875 cannot be rolled back: % row(s) carry 3%% or 40%% GST, which the older list does not hold.', v_n;
  END IF;
END $$;

CREATE OR REPLACE FUNCTION public.replace_bank_transaction_splits(
    p_firm_id  UUID,
    p_txn_id   UUID,
    p_splits   JSONB,           -- [{account_id, amount_paise, narration}, ...]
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

    RETURN QUERY
    INSERT INTO public.bank_transaction_splits
        (firm_id, client_id, bank_transaction_id, account_id, amount_paise,
         narration, sequence_no, created_by)
    SELECT p_firm_id, v_txn.client_id, p_txn_id,
           (e->>'account_id')::uuid,
           (e->>'amount_paise')::bigint,
           nullif(btrim(coalesce(e->>'narration', '')), ''),
           (ord - 1)::int,
           p_actor_id
      FROM jsonb_array_elements(p_splits) WITH ORDINALITY AS t(e, ord)
    RETURNING *;
END;
$$;

DROP INDEX IF EXISTS public.idx_bank_txn_gst_by_leg;
ALTER TABLE public.bank_transactions
  DROP CONSTRAINT IF EXISTS bank_transactions_memo_check, DROP CONSTRAINT IF EXISTS bank_transactions_gst_by_leg_check,
  DROP CONSTRAINT IF EXISTS bank_transactions_a_returned_cheque_is_posted, DROP COLUMN IF EXISTS cheque_returned_on,
  DROP COLUMN IF EXISTS memo_is_narration, DROP COLUMN IF EXISTS memo, DROP COLUMN IF EXISTS gst_by_leg;
ALTER TABLE public.bank_transaction_splits
  DROP CONSTRAINT IF EXISTS bank_transaction_splits_gst_rate_bps_check,
  DROP CONSTRAINT IF EXISTS bank_transaction_splits_gst_credit_blocked_clause_check,
  DROP CONSTRAINT IF EXISTS bank_transaction_splits_table_3_2_check,
  DROP COLUMN IF EXISTS gst_rate_bps, DROP COLUMN IF EXISTS gst_is_interstate, DROP COLUMN IF EXISTS gst_credit_blocked_clause,
  DROP COLUMN IF EXISTS gst_place_of_supply, DROP COLUMN IF EXISTS gst_recipient_class;
ALTER TABLE public.bank_transactions DROP CONSTRAINT IF EXISTS bank_transactions_gst_rate_bps_check;
ALTER TABLE public.bank_transactions ADD CONSTRAINT bank_transactions_gst_rate_bps_check
  CHECK (gst_rate_bps IS NULL OR gst_rate_bps IN (0, 500, 1200, 1800, 2800));
ALTER TABLE public.bank_matching_rules DROP CONSTRAINT IF EXISTS bank_matching_rules_gst_rate_bps_check;
ALTER TABLE public.bank_matching_rules ADD CONSTRAINT bank_matching_rules_gst_rate_bps_check
  CHECK (suggested_gst_rate_bps IS NULL OR suggested_gst_rate_bps IN (0, 500, 1200, 1800, 2800));
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_disposal_gst_rate_bps_check;
ALTER TABLE public.fixed_assets ADD CONSTRAINT fixed_assets_disposal_gst_rate_bps_check
  CHECK (disposal_gst_rate_bps IS NULL OR disposal_gst_rate_bps IN (0, 500, 1200, 1800, 2800));
ALTER TABLE public.post_dated_cheques
  DROP CONSTRAINT IF EXISTS post_dated_cheques_tds_is_a_receipts, DROP COLUMN IF EXISTS tds_paise;
ALTER TABLE public.receipts
  DROP CONSTRAINT IF EXISTS receipts_a_return_reason_has_a_day,
  DROP COLUMN IF EXISTS cheque_returned_on, DROP COLUMN IF EXISTS cheque_return_reason;
ALTER TABLE public.purchase_payments
  DROP CONSTRAINT IF EXISTS purchase_payments_a_return_reason_has_a_day,
  DROP COLUMN IF EXISTS cheque_returned_on, DROP COLUMN IF EXISTS cheque_return_reason;
COMMIT;
