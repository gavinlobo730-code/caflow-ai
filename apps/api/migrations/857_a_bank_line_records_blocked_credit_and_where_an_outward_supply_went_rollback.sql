-- Rollback for 857.
--
-- Dropping the columns loses which bank payments the CA recorded as blocked under s.17(5) and where a supply received into the bank
-- went, which nothing else holds. So it is refused while any line carries one; export bank_transactions(id,
-- gst_credit_blocked_clause, gst_place_of_supply, gst_recipient_class) WHERE any is NOT NULL and clear them first. Blocked credit
-- recorded on a bank line would then be claimed again on the return.

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'bank_transactions' AND column_name = 'gst_credit_blocked_clause')
     AND EXISTS (SELECT 1 FROM public.bank_transactions
                 WHERE gst_credit_blocked_clause IS NOT NULL OR gst_place_of_supply IS NOT NULL OR gst_recipient_class IS NOT NULL) THEN
    RAISE EXCEPTION 'A bank line''s blocked credit or place of supply is held: export and clear the three columns before rolling back 857.';
  END IF;
END
$$;

ALTER TABLE public.bank_transactions
  DROP CONSTRAINT IF EXISTS bank_transactions_gst_recipient_class_check,
  DROP CONSTRAINT IF EXISTS bank_transactions_gst_place_of_supply_check,
  DROP CONSTRAINT IF EXISTS bank_transactions_gst_credit_blocked_clause_check;

ALTER TABLE public.bank_transactions
  DROP COLUMN IF EXISTS gst_recipient_class,
  DROP COLUMN IF EXISTS gst_place_of_supply,
  DROP COLUMN IF EXISTS gst_credit_blocked_clause;
