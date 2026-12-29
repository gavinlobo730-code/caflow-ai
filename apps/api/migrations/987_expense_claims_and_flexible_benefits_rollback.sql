-- Rolls back migration 987. Refuses where a claim or a flexible benefit has been recorded: a payslip may have paid it.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.payroll_claims) OR EXISTS (SELECT 1 FROM public.payroll_flexible_plans) THEN
    RAISE EXCEPTION 'migration 987 is not rolled back: claims or flexible benefits are recorded';
  END IF;
EXCEPTION WHEN undefined_table THEN NULL;
END $$;
DROP TABLE IF EXISTS public.payroll_claims, public.payroll_flexible_plans, public.payroll_claim_kinds;
COMMIT;
