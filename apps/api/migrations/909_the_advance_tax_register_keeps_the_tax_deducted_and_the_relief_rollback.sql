-- Rollback for 909. Refused while a register holds either figure, which nothing else holds: export advance_tax_payments(id, tds_tcs_paise,
-- relief_paise) WHERE either is NOT NULL and clear them first.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'advance_tax_payments'
             AND column_name = 'tds_tcs_paise') THEN
    IF EXISTS (SELECT 1 FROM public.advance_tax_payments WHERE tds_tcs_paise IS NOT NULL OR relief_paise IS NOT NULL) THEN
      RAISE EXCEPTION 'rollback 909: some registers hold the tax deducted or the relief; export and clear them first';
    END IF;
  END IF;
END $$;
ALTER TABLE public.advance_tax_payments DROP CONSTRAINT IF EXISTS advance_tax_payments_credits_not_negative;
ALTER TABLE public.advance_tax_payments DROP COLUMN IF EXISTS tds_tcs_paise, DROP COLUMN IF EXISTS relief_paise;
