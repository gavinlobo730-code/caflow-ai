-- 968: a payment in lieu of salary has its own line, and somebody who has already left can be paid (POST-B-166).
--
-- Section 17(3) of the Income-tax Act 1961 (section 18(1) of the 2025 Act) names the payments that are "profits in lieu of salary". The month's
-- one-time earnings gain the three of them an employer pays through a run, and the payslip keeps how much of what it paid was one, so the year's salary
-- statement can carry it on its own line. A settlement keeps one row for each departure; a payment made after it is a row of its own, with its own day.
--
-- Additive. No row is changed: nothing recorded so far was one of these.

ALTER TABLE public.payroll_one_time_earnings DROP CONSTRAINT IF EXISTS payroll_one_time_earning_kind_is_known;
ALTER TABLE public.payroll_one_time_earnings ADD CONSTRAINT payroll_one_time_earning_kind_is_known CHECK (
  kind IN ('incentive', 'bonus', 'ex_gratia', 'arrears', 'commission', 'reimbursement', 'overtime', 'other', 'joining', 'terms_changed', 'keyman'));

-- Signed, as `one_time_taxable_paise` beside it is: a row may recover an earlier overpayment of the same kind.
ALTER TABLE public.payroll_slips ADD COLUMN IF NOT EXISTS one_time_in_lieu_paise BIGINT NOT NULL DEFAULT 0;

-- The settlement screen has always offered "retired" and "deceased", and the table refused both.
ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_status_check;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_status_check CHECK (
  status IN ('active', 'resigned', 'retired', 'terminated', 'deceased'));

ALTER TABLE public.payroll_settlements ADD COLUMN IF NOT EXISTS later_payment_on DATE;
ALTER TABLE public.payroll_settlements DROP CONSTRAINT IF EXISTS payroll_settlements_later_payment_is_after_leaving;
ALTER TABLE public.payroll_settlements ADD CONSTRAINT payroll_settlements_later_payment_is_after_leaving CHECK (
  later_payment_on IS NULL OR later_payment_on > leaving_date);
COMMENT ON COLUMN public.payroll_settlements.later_payment_on IS
  'The day of a payment made to somebody who had already left (section 17(3)(iii)(B)). NULL for the full and final settlement itself.';

-- One settlement for each departure, and one later payment to a person on a day: the second would double the ledger entry and the year's salary.
DROP INDEX IF EXISTS public.payroll_settlements_employee_leaving_key;
CREATE UNIQUE INDEX IF NOT EXISTS payroll_settlements_one_for_each_departure
  ON public.payroll_settlements (employee_id, leaving_date) WHERE later_payment_on IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS payroll_settlements_one_later_payment_a_day
  ON public.payroll_settlements (employee_id, later_payment_on) WHERE later_payment_on IS NOT NULL;
