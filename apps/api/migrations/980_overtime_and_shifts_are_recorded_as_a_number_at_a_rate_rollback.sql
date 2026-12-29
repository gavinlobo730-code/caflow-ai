-- Rollback of migration 980. Refused while hours, a shift allowance or a payslip's lines are recorded: dropping them would lose how somebody's pay was worked out.
BEGIN;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.payroll_one_time_earnings WHERE quantity IS NOT NULL OR kind = 'shift')
     OR EXISTS (SELECT 1 FROM public.payroll_slips WHERE one_time_lines <> '[]'::jsonb) THEN
    RAISE EXCEPTION 'Migration 980 cannot be rolled back: overtime hours, a shift allowance or a payslip''s own lines are recorded';
  END IF;
END $$;
ALTER TABLE public.payroll_slips DROP COLUMN IF EXISTS one_time_lines;
ALTER TABLE public.payroll_one_time_earnings DROP COLUMN IF EXISTS quantity;
ALTER TABLE public.payroll_one_time_earnings DROP COLUMN IF EXISTS rate_paise;
ALTER TABLE public.payroll_one_time_earnings DROP CONSTRAINT IF EXISTS payroll_one_time_earning_kind_is_known;
ALTER TABLE public.payroll_one_time_earnings ADD CONSTRAINT payroll_one_time_earning_kind_is_known CHECK (
  kind IN ('incentive', 'bonus', 'ex_gratia', 'arrears', 'commission', 'reimbursement', 'overtime', 'other', 'joining', 'terms_changed', 'keyman'));
COMMIT;
