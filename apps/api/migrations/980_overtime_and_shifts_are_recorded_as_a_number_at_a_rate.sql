-- Migration 980: overtime and shifts are recorded as so many hours or shifts at a rate, and a payslip keeps each payment of the month by name (POST-B-148).
--
-- WHAT WAS MISSING
--
-- Overtime was one amount somebody had worked out elsewhere. Section 14 of the Code on Wages, 2019 sets it by the hour ("for every hour or for part of an hour so worked
-- in excess, at the overtime rate which shall not be less than twice the normal rate of wages"), so neither the client nor the employee could see how it came about, and
-- nothing could say that a rate was too low. And the month's payments beside the monthly pay (a bonus, arrears, overtime) reached the payslip as one figure.
--
-- WHAT THIS DOES
--
-- 1. `payroll_one_time_earnings` may carry a number and a rate: hours for overtime, shifts for the new kind 'shift'. Where they are given the amount is exactly the one
--    times the other. An amount alone is still accepted.
-- 2. `payroll_slips.one_time_lines` keeps each payment of the month as it was paid, by name, with its hours and rate.
--
-- Additive. No row and no payslip changes: an earlier slip has no lines and still prints its one figure.

BEGIN;

ALTER TABLE public.payroll_one_time_earnings ADD COLUMN IF NOT EXISTS quantity   NUMERIC(8,2);
ALTER TABLE public.payroll_one_time_earnings ADD COLUMN IF NOT EXISTS rate_paise BIGINT;

ALTER TABLE public.payroll_one_time_earnings DROP CONSTRAINT IF EXISTS payroll_one_time_earning_kind_is_known;
ALTER TABLE public.payroll_one_time_earnings ADD CONSTRAINT payroll_one_time_earning_kind_is_known CHECK (
  kind IN ('incentive', 'bonus', 'ex_gratia', 'arrears', 'commission', 'reimbursement', 'overtime', 'other', 'joining', 'terms_changed', 'keyman', 'shift'));

ALTER TABLE public.payroll_one_time_earnings DROP CONSTRAINT IF EXISTS payroll_one_time_earning_is_the_number_at_the_rate;
ALTER TABLE public.payroll_one_time_earnings ADD CONSTRAINT payroll_one_time_earning_is_the_number_at_the_rate CHECK (
  CASE WHEN quantity IS NULL AND rate_paise IS NULL THEN TRUE
       ELSE coalesce(kind IN ('overtime', 'shift') AND quantity > 0 AND quantity <= CASE kind WHEN 'overtime' THEN 744 ELSE 62 END AND rate_paise > 0
                     AND amount_paise = round(quantity * rate_paise), FALSE) END);

COMMENT ON COLUMN public.payroll_one_time_earnings.quantity IS
  'Hours of overtime or number of shifts (POST-B-148). NULL where the amount was typed as it is.';
COMMENT ON COLUMN public.payroll_one_time_earnings.rate_paise IS
  'What each hour or shift is paid, in paise. The amount is exactly quantity times this.';

ALTER TABLE public.payroll_slips ADD COLUMN IF NOT EXISTS one_time_lines JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_one_time_lines_is_a_list;
ALTER TABLE public.payroll_slips ADD CONSTRAINT payroll_slips_one_time_lines_is_a_list CHECK (jsonb_typeof(one_time_lines) = 'array');
COMMENT ON COLUMN public.payroll_slips.one_time_lines IS
  'Each one-time payment of the month as it was paid: kind, label, amount and, for overtime and shifts, how many and at what rate. Empty on a slip made before migration 980.';

COMMIT;
