-- Rollback of migration 837: the five Table 17 columns and their checks go; nothing else read them.
ALTER TABLE public.gstr9c_reconciliations DROP CONSTRAINT IF EXISTS gstr9c_reconciliations_furnished_after_year_check;
ALTER TABLE public.gstr9c_reconciliations DROP CONSTRAINT IF EXISTS gstr9c_reconciliations_late_fee_paid_sgst_check;
ALTER TABLE public.gstr9c_reconciliations DROP CONSTRAINT IF EXISTS gstr9c_reconciliations_late_fee_paid_cgst_check;
ALTER TABLE public.gstr9c_reconciliations DROP CONSTRAINT IF EXISTS gstr9c_reconciliations_late_fee_paid_igst_check;
ALTER TABLE public.gstr9c_reconciliations
    DROP COLUMN IF EXISTS late_fee_paid_sgst_paise,
    DROP COLUMN IF EXISTS late_fee_paid_cgst_paise,
    DROP COLUMN IF EXISTS late_fee_paid_igst_paise,
    DROP COLUMN IF EXISTS gstr9c_furnished_on,
    DROP COLUMN IF EXISTS gstr9c_required;
