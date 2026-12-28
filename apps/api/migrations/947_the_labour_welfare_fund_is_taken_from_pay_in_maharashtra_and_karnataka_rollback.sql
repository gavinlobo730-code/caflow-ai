-- Rolls back migration 947. Refuses while a payroll slip or a payment holds a Labour Welfare Fund amount: dropping the columns would leave the
-- net pay and the ledger entry of a released month without the figure that explains them. The ledger account is left in the chart.
BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.payroll_slips WHERE lwf_employee_paise <> 0 OR lwf_employer_paise <> 0)
     OR EXISTS (SELECT 1 FROM public.statutory_remittances WHERE scheme = 'lwf') THEN
    RAISE EXCEPTION 'migration 947 cannot be rolled back: a payslip or a payment holds a Labour Welfare Fund amount';
  END IF;
END $$;

ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittance_lwf_is_a_payment;
ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittances_scheme_check;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittances_scheme_check
  CHECK (scheme IN ('esic', 'professional_tax', 'epf'));
ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittance_state_belongs_to_pt;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittance_state_belongs_to_pt
  CHECK ((scheme = 'professional_tax' AND state IS NOT NULL) OR (scheme IN ('esic', 'epf') AND state IS NULL));

ALTER TABLE public.payroll_runs DROP COLUMN IF EXISTS total_lwf_paise;
ALTER TABLE public.payroll_slips DROP COLUMN IF EXISTS lwf_employee_paise, DROP COLUMN IF EXISTS lwf_employer_paise;
ALTER TABLE public.payroll_employees DROP COLUMN IF EXISTS lwf_left_out_as;
DROP TABLE IF EXISTS public.client_lwf_registrations;

COMMIT;
