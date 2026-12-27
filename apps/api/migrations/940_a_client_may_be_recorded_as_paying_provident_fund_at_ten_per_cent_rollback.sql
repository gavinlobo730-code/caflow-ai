-- Rollback of migration 940. Every client is worked at twelve per cent. again; what was recorded is lost.
BEGIN;
ALTER TABLE public.client_payroll_settings DROP CONSTRAINT IF EXISTS client_payroll_settings_pf_reduced_check;
ALTER TABLE public.client_payroll_settings
  DROP COLUMN IF EXISTS pf_reduced_class,
  DROP COLUMN IF EXISTS pf_reduced_from,
  DROP COLUMN IF EXISTS pf_reduced_to;
COMMIT;
