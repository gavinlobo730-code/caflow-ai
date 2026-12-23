-- Rollback of migration 862. It refuses while a mail to an employee is on record or an employee has made a choice, because the narrower
-- checks could not be put back and the choice would be lost. A log row already erased is not brought back: the law had it erased.
BEGIN;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.practice_email_log WHERE recipient_kind = 'employee')
     OR EXISTS (SELECT 1 FROM public.email_outbox WHERE recipient_kind = 'employee')
     OR EXISTS (SELECT 1 FROM public.payroll_employees WHERE payslip_email_enabled IS NOT NULL) THEN
    RAISE EXCEPTION 'migration 862 is in use: an employee was emailed about a payslip or chose whether to be';
  END IF;
END $$;

ALTER TABLE public.email_outbox DROP CONSTRAINT IF EXISTS email_outbox_recipient_kind_check;
ALTER TABLE public.email_outbox ADD CONSTRAINT email_outbox_recipient_kind_check CHECK (recipient_kind IN ('staff', 'client_contact'));
ALTER TABLE public.practice_email_log DROP CONSTRAINT IF EXISTS practice_email_log_recipient_kind_check;
ALTER TABLE public.practice_email_log ADD CONSTRAINT practice_email_log_recipient_kind_check CHECK (recipient_kind IN ('staff', 'client_contact'));

ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_payslip_email_choice_is_dated;
ALTER TABLE public.payroll_employees DROP COLUMN IF EXISTS payslip_email_enabled, DROP COLUMN IF EXISTS payslip_email_chosen_at;

DROP FUNCTION IF EXISTS public.erase_expired_access_logs(uuid, boolean, integer);
DROP INDEX IF EXISTS public.idx_login_sessions_firm_seen;

-- Migration 799's body, word for word.
CREATE OR REPLACE FUNCTION public.personal_data_access_log_block_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'public', 'pg_catalog'
AS $$
BEGIN
  RAISE EXCEPTION 'personal_data_access_log is append-only; % is not permitted', TG_OP;
END;
$$;

COMMENT ON TABLE public.personal_data_access_log IS
  'POST-B-008, migration 799. One row per sensitive read the API served (an employee''s payroll record or slips, a bank statement, '
  'a stored document, an export): who, which client, what, when. Append-only: UPDATE and DELETE are refused by trigger. Kept 12 '
  'months at least (the owner''s decision of 1-12-2026): nothing removes a row, and a tidy-up added later must keep the last 12 months.';

DROP FUNCTION IF EXISTS public.access_log_may_be_erased(timestamptz);
DROP FUNCTION IF EXISTS public.access_log_erasure_from();

COMMIT;
