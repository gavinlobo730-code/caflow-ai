-- Rollback of migration 912. A slip released with a voluntary contribution keeps its deduction; which part was voluntary is lost.
BEGIN;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_pf_voluntary_is_within_the_deduction;
ALTER TABLE public.payroll_slips DROP COLUMN IF EXISTS pf_voluntary_paise, DROP COLUMN IF EXISTS pf_voluntary_wages_paise;
DROP TABLE IF EXISTS public.payroll_voluntary_pf;
COMMIT;
