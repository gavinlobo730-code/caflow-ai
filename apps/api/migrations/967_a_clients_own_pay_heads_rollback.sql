-- Rolls back migration 967. Refuses while a payroll slip holds an amount under a client's own pay head: dropping the columns would leave the gross, the net
-- and the ledger entry of a released month without the lines that explain them. The ledger account is left in the chart.
BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.payroll_slips WHERE own_earnings_paise <> 0 OR own_deductions_paise <> 0 OR own_heads <> '[]'::jsonb) THEN
    RAISE EXCEPTION 'migration 967 cannot be rolled back: a payslip holds an amount under a client''s own pay head';
  END IF;
END $$;

ALTER TABLE public.payroll_runs DROP COLUMN IF EXISTS total_own_deductions_paise;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_own_heads_are_not_negative;
ALTER TABLE public.payroll_slips
  DROP COLUMN IF EXISTS own_heads, DROP COLUMN IF EXISTS own_earnings_paise, DROP COLUMN IF EXISTS own_pf_wages_paise,
  DROP COLUMN IF EXISTS own_esi_wages_paise, DROP COLUMN IF EXISTS own_not_taxable_paise, DROP COLUMN IF EXISTS own_deductions_paise;
DROP TABLE IF EXISTS public.payroll_employee_pay_heads;
DROP TABLE IF EXISTS public.payroll_pay_heads;

COMMIT;
