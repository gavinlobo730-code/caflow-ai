-- Rollback of migration 978. Refused once a payslip holds a contribution: the ledger entry that posted it would then have nothing behind it.
BEGIN;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.payroll_slips WHERE nps_employer_paise > 0) THEN
    RAISE EXCEPTION 'Migration 978 cannot be rolled back: a payslip holds an employer''s NPS contribution';
  END IF;
END $$;
ALTER TABLE public.payroll_runs DROP COLUMN IF EXISTS total_nps_paise;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_nps_is_not_negative;
ALTER TABLE public.payroll_slips DROP COLUMN IF EXISTS nps_employer_paise;
DROP TABLE IF EXISTS public.payroll_employer_nps;
COMMIT;
