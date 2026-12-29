-- Rollback for 968. Forward-only in practice: a payment recorded after leaving, a one-time earning of one of the three new kinds and an employee marked retired
-- or deceased would each be refused by the older rule, so this stops (and changes nothing) while any of them exists.
BEGIN;

DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.payroll_settlements WHERE later_payment_on IS NOT NULL)
     OR EXISTS (SELECT 1 FROM public.payroll_one_time_earnings WHERE kind IN ('joining', 'terms_changed', 'keyman'))
     OR EXISTS (SELECT 1 FROM public.payroll_employees WHERE status IN ('retired', 'deceased')) THEN
    RAISE EXCEPTION '968 cannot be rolled back: records that only it allows exist';
  END IF;
END $$;

DROP INDEX IF EXISTS public.payroll_settlements_one_later_payment_a_day;
DROP INDEX IF EXISTS public.payroll_settlements_one_for_each_departure;
CREATE UNIQUE INDEX IF NOT EXISTS payroll_settlements_employee_leaving_key ON public.payroll_settlements (employee_id, leaving_date);
ALTER TABLE public.payroll_settlements DROP CONSTRAINT IF EXISTS payroll_settlements_later_payment_is_after_leaving;
ALTER TABLE public.payroll_settlements DROP COLUMN IF EXISTS later_payment_on;
ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_status_check;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_status_check CHECK (status IN ('active', 'resigned', 'terminated'));
ALTER TABLE public.payroll_slips DROP COLUMN IF EXISTS one_time_in_lieu_paise;
ALTER TABLE public.payroll_one_time_earnings DROP CONSTRAINT IF EXISTS payroll_one_time_earning_kind_is_known;
ALTER TABLE public.payroll_one_time_earnings ADD CONSTRAINT payroll_one_time_earning_kind_is_known CHECK (
  kind IN ('incentive', 'bonus', 'ex_gratia', 'arrears', 'commission', 'reimbursement', 'overtime', 'other'));

COMMIT;
