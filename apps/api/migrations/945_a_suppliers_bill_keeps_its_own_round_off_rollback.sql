-- 945 rollback. Refuses while a bill holds a round-off or the paper's tax: dropping the column would leave a total its own parts do not reach.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.purchase_bills WHERE round_off_paise <> 0 OR tax_as_printed) THEN
    RAISE EXCEPTION 'bills hold a round-off or the tax as printed; 945 is not rolled back while they do' USING ERRCODE = 'P0001';
  END IF;
END $$;

ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_round_off_is_under_a_rupee;
ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS tax_as_printed, DROP COLUMN IF EXISTS round_off_paise;
