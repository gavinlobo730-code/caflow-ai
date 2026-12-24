-- Rollback of 883. What was recorded in the column is lost with it.
BEGIN;
ALTER TABLE public.payroll_employees DROP COLUMN IF EXISTS person_with_disability;
COMMIT;
