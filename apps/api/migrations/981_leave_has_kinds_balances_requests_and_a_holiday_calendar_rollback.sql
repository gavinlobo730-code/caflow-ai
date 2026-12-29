-- Rollback of migration 981. Refused while leave is recorded: dropping it would lose what people were given and took.
BEGIN;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.payroll_leave_requests) OR EXISTS (SELECT 1 FROM public.payroll_leave_openings) OR EXISTS (SELECT 1 FROM public.payroll_leave_kinds)
     OR EXISTS (SELECT 1 FROM public.attendance WHERE other_leaves <> 0 OR days_present % 1 <> 0 OR casual_leaves % 1 <> 0 OR sick_leaves % 1 <> 0 OR earned_leaves % 1 <> 0)
     OR EXISTS (SELECT 1 FROM public.payroll_slips WHERE days_present % 1 <> 0) THEN
    RAISE EXCEPTION 'Migration 981 cannot be rolled back: kinds of leave, requests, balances or half days are recorded';
  END IF;
END $$;
ALTER TABLE public.payroll_slips ALTER COLUMN days_present TYPE INTEGER;
ALTER TABLE public.attendance DROP CONSTRAINT IF EXISTS attendance_days_are_within_a_month;
ALTER TABLE public.attendance DROP CONSTRAINT IF EXISTS attendance_days_add_up_to_the_working_days;
ALTER TABLE public.attendance
  DROP COLUMN IF EXISTS other_leaves, ALTER COLUMN days_present TYPE INTEGER, ALTER COLUMN casual_leaves TYPE INTEGER,
  ALTER COLUMN sick_leaves TYPE INTEGER, ALTER COLUMN earned_leaves TYPE INTEGER;
ALTER TABLE public.attendance ADD CONSTRAINT attendance_days_are_within_a_month CHECK (
  working_days BETWEEN 1 AND 31 AND days_present >= 0 AND casual_leaves >= 0 AND sick_leaves >= 0 AND earned_leaves >= 0 AND lop_days >= 0) NOT VALID;
ALTER TABLE public.attendance ADD CONSTRAINT attendance_days_add_up_to_the_working_days CHECK (
  days_present + casual_leaves + sick_leaves + earned_leaves + lop_days = working_days) NOT VALID;
ALTER TABLE public.payroll_employees DROP COLUMN IF EXISTS reports_to_employee_id;
DROP TABLE IF EXISTS public.payroll_leave_requests, public.payroll_leave_openings, public.payroll_leave_holidays, public.payroll_leave_kinds, public.payroll_leave_settings;
DROP FUNCTION IF EXISTS public.payroll_leave_requests_do_not_overlap();
COMMIT;
