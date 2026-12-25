-- Rollback for 908. The older lists do not hold 'fa', so it is refused while any line or part names it: export and clear those first. The
-- credit on such a payment would then be claimed on the return.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.bank_transactions WHERE gst_credit_blocked_clause = 'fa')
     OR EXISTS (SELECT 1 FROM public.bank_transaction_splits WHERE gst_credit_blocked_clause = 'fa') THEN
    RAISE EXCEPTION 'rollback 908: a bank line names clause (fa) of section 17(5); export and clear it first';
  END IF;
END $$;
ALTER TABLE public.bank_transactions DROP CONSTRAINT IF EXISTS bank_transactions_gst_credit_blocked_clause_check;
ALTER TABLE public.bank_transactions ADD CONSTRAINT bank_transactions_gst_credit_blocked_clause_check
  CHECK (gst_credit_blocked_clause IS NULL OR (
    gst_credit_blocked_clause IN ('a', 'aa', 'ab', 'b_i', 'b_ii', 'b_iii', 'c', 'd', 'e', 'f', 'g', 'h', 'i')
    AND coalesce(gst_rate_bps, 0) > 0 AND coalesce(debit_paise, 0) > 0));
ALTER TABLE public.bank_transaction_splits DROP CONSTRAINT IF EXISTS bank_transaction_splits_gst_credit_blocked_clause_check;
ALTER TABLE public.bank_transaction_splits ADD CONSTRAINT bank_transaction_splits_gst_credit_blocked_clause_check
  CHECK (gst_credit_blocked_clause IS NULL OR (
    gst_credit_blocked_clause IN ('a', 'aa', 'ab', 'b_i', 'b_ii', 'b_iii', 'c', 'd', 'e', 'f', 'g', 'h', 'i')
    AND coalesce(gst_rate_bps, 0) > 0));
