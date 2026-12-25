-- Migration 909: the advance-tax register keeps the tax deducted at source and the relief its instalments are measured against
-- (POST-A-869).
--
-- WHY. Explanation 1 to section 234C (docs/compliance/sources/income-tax/ita-1961-s234C.txt) measures an instalment against the tax on the
-- year's income LESS the tax deductible or collectible at source and the reliefs. Since 25-12-2026 the advance-tax screen takes both and
-- sends them with the saving, so the compliance calendar's instalments are judged the same way, but the register had nowhere to keep them:
-- a register opened again measured the instalments against the estimate alone until they were typed again.
--
-- WHAT. Two nullable amounts beside `estimated_tax_paise`, repeated on each instalment's row as that figure is. NULL = not recorded (every
-- row written before this), which is not zero: a screen says it was not kept. No code reads them until the change that ships after this one.
-- The table is written by the API only (migration 902).

ALTER TABLE public.advance_tax_payments
  ADD COLUMN IF NOT EXISTS tds_tcs_paise BIGINT,
  ADD COLUMN IF NOT EXISTS relief_paise BIGINT;

ALTER TABLE public.advance_tax_payments DROP CONSTRAINT IF EXISTS advance_tax_payments_credits_not_negative;
ALTER TABLE public.advance_tax_payments ADD CONSTRAINT advance_tax_payments_credits_not_negative
  CHECK (coalesce(tds_tcs_paise, 0) >= 0 AND coalesce(relief_paise, 0) >= 0);

COMMENT ON COLUMN public.advance_tax_payments.tds_tcs_paise IS
  'The tax deducted or collected at source the CA estimated for the year when this register was saved, in paise; NULL = not recorded. '
  'Section 234C, Explanation 1. Migration 909, POST-A-869.';
COMMENT ON COLUMN public.advance_tax_payments.relief_paise IS
  'The relief under sections 89, 90, 90A and 91 the CA estimated for the year when this register was saved, in paise; NULL = not recorded. '
  'Section 234C, Explanation 1. Migration 909, POST-A-869.';
