-- Rollback of migration 901. The record of another employer's salary goes, and the four slip columns that kept what a slip's tax
-- was computed with. A slip released while the record existed keeps its tax figure; only the working beside it is lost.
BEGIN;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_other_employer_figures_check;
ALTER TABLE public.payroll_slips
  DROP COLUMN IF EXISTS other_employer_salary_in_tds_estimate_paise,
  DROP COLUMN IF EXISTS other_employer_tds_credited_paise,
  DROP COLUMN IF EXISTS tds_with_other_employer_paise,
  DROP COLUMN IF EXISTS tds_on_own_salary_alone_paise;
DROP TABLE IF EXISTS public.payroll_other_employer_salary;
COMMIT;
