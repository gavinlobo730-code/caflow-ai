-- Rollback of 939. It drops what the CA recorded about where a Tamil Nadu employee works and the income stated for them; no payslip changes.

BEGIN;

ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_pt_half_yearly_income_check;
ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_pt_local_body_check;
ALTER TABLE public.payroll_employees
  DROP COLUMN IF EXISTS pt_half_yearly_income_fy,
  DROP COLUMN IF EXISTS pt_half_yearly_income_paise,
  DROP COLUMN IF EXISTS pt_local_body;

COMMIT;
