-- Rollback of migration 847: removes the recorded date (the employer's ESI share is then charged for every insured employee again).

BEGIN;

ALTER TABLE public.payroll_employees DROP COLUMN IF EXISTS esi_disability_relief_from;

COMMIT;
