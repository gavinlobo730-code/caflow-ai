-- Migration 862 (POST-A-769, POST-B-158): access and traffic logs are erased a year on, and an employee is told by email that a
-- payslip is ready.
--
-- ═══ 1. THE LOGS (POST-A-769) ══════════════════════════════════════════════════════════════════════════════════════════════════
-- THE TEXT, read from the stored Rules (docs/compliance/sources/dpdp/dpdp-rules-2025-gsr-846e-2025-11-13.txt): rule 8(3) of the
-- Digital Personal Data Protection Rules, 2025 has a Data Fiduciary "retain, in respect of any processing of personal data undertaken
-- by it ... such personal data, associated traffic data and other logs of the processing for a minimum period of one year from the date
-- of such processing ... after which the Data Fiduciary shall cause such personal data and logs to be erased, unless further retention is
-- required for compliance with any other law". Rule 1(4) puts rule 8 in force eighteen months after publication: 13-05-2027.
--
-- WHICH TABLES, AND WHY THESE
--   * personal_data_access_log (who opened a person's payroll, bank or document record), login_events and login_sessions (sign-ins, with
--     the address and browser), client_portal_sessions (when a client's contact used the portal) and practice_email_log (which address a
--     notice was sent to) are logs of processing and are DELETED.
--   * ai_usage_events counts model calls and holds one thing about a person, the member who made the call: that id is REMOVED and the
--     count stays, so a firm's past usage does not change.
--   * audit_log is NOT touched. It is the edit log rule 3(1) of the Companies (Accounts) Rules, 2014 has a company's accounting software
--     keep, and section 128(5) of the Companies Act, 2013 keeps books for eight financial years: retention required by another law.
--   * email_outbox already empties itself, and nothing writes activity_logs.
--
-- HOW LONG IS A YEAR: a row is erased once its INDIAN day is more than a year before today, so every row is held for its whole year.
-- NOTHING IS ERASED BEFORE 13-05-2027: `access_log_erasure_from()` is that one date and both functions below ask it.
-- `erase_expired_access_logs` counts first and erases only when told to; it is the server's alone.
-- personal_data_access_log refuses every change and deletion by trigger (migration 799). It still does, but for the deletion of a row
-- past its year once the rule is in force. Derived from 799, the only migration that defines that function.
--
-- ═══ 2. THE PAYSLIP EMAIL (POST-B-158) ═════════════════════════════════════════════════════════════════════════════════════════
-- The owner decided on 1-12-2026 that, when a payroll run is released, each employee who uses the employee portal gets one email with a
-- link and no figure in it, that each may opt out, and that a failed send can be tried again without a second copy.
--   * payroll_employees.payslip_email_enabled: NULL until the employee chooses (the email is sent), and the day they chose.
--   * practice_email_log and email_outbox take a third kind of recipient, 'employee'. Derived from migrations 450 and 472.
--
-- Additive: no row is changed or removed when this runs.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

-- ── 1. the logs ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.access_log_erasure_from()
RETURNS date
LANGUAGE sql
IMMUTABLE
SET search_path TO 'public', 'pg_catalog'
AS $$ SELECT DATE '2027-05-13' $$;

COMMENT ON FUNCTION public.access_log_erasure_from() IS
  'Migration 862. The day rule 8 of the DPDP Rules 2025 comes into force (rule 1(4)). No log is erased before it.';

CREATE OR REPLACE FUNCTION public.access_log_may_be_erased(p_at timestamptz)
RETURNS boolean
LANGUAGE sql
STABLE
SET search_path TO 'public', 'pg_catalog'
AS $$
  SELECT p_at IS NOT NULL
     AND (now() AT TIME ZONE 'Asia/Kolkata')::date >= public.access_log_erasure_from()
     AND (p_at AT TIME ZONE 'Asia/Kolkata')::date < ((now() AT TIME ZONE 'Asia/Kolkata')::date - INTERVAL '1 year')::date
$$;

COMMENT ON FUNCTION public.access_log_may_be_erased(timestamptz) IS
  'Migration 862. Whether a log row of this instant is past the year rule 8(3) of the DPDP Rules 2025 keeps it for, by the Indian day.';

CREATE OR REPLACE FUNCTION public.personal_data_access_log_block_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'public', 'pg_catalog'
AS $$
BEGIN
  -- Rule 8(3) of the DPDP Rules 2025 has the row erased once its year is over (migration 862). Nothing else is ever permitted.
  IF TG_OP = 'DELETE' AND public.access_log_may_be_erased(OLD.created_at) THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION 'personal_data_access_log is append-only; % is not permitted', TG_OP;
END;
$$;

COMMENT ON TABLE public.personal_data_access_log IS
  'POST-B-008, migration 799. One row per sensitive read the API served (an employee''s payroll record or slips, a bank statement, '
  'a stored document, an export): who, which client, what, when. Append-only: UPDATE and DELETE are refused by trigger, but for the '
  'deletion of a row more than a year old from 13-05-2027 (rule 8(3) of the DPDP Rules 2025, migration 862). Kept 12 months at least '
  '(the owner''s decision of 1-12-2026).';

CREATE INDEX IF NOT EXISTS idx_login_sessions_firm_seen ON public.login_sessions (firm_id, last_seen_at);

CREATE OR REPLACE FUNCTION public.erase_expired_access_logs(p_firm_id uuid, p_apply boolean DEFAULT false, p_at_most integer DEFAULT 5000)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path TO 'public', 'pg_catalog'
AS $$
DECLARE
  v_due    jsonb;
  v_erased jsonb := '{}'::jsonb;
  v_n      integer;
BEGIN
  IF p_firm_id IS NULL THEN
    RAISE EXCEPTION 'erase_expired_access_logs: a firm is required';
  END IF;
  IF p_at_most IS NULL OR p_at_most < 1 THEN
    RAISE EXCEPTION 'erase_expired_access_logs: the most rows to erase in one run must be at least 1';
  END IF;

  -- A sign-in that failed for an address belonging to no firm has no firm_id: it is counted and erased with whichever firm runs first.
  SELECT jsonb_build_object(
    'personal_data_access_log', (SELECT count(*) FROM public.personal_data_access_log
                                  WHERE firm_id = p_firm_id AND public.access_log_may_be_erased(created_at)),
    'login_events',             (SELECT count(*) FROM public.login_events
                                  WHERE (firm_id = p_firm_id OR firm_id IS NULL) AND public.access_log_may_be_erased(created_at)),
    'login_sessions',           (SELECT count(*) FROM public.login_sessions
                                  WHERE firm_id = p_firm_id AND public.access_log_may_be_erased(GREATEST(last_seen_at, ended_at))),
    'client_portal_sessions',   (SELECT count(*) FROM public.client_portal_sessions
                                  WHERE firm_id = p_firm_id AND public.access_log_may_be_erased(created_at)),
    'practice_email_log',       (SELECT count(*) FROM public.practice_email_log
                                  WHERE firm_id = p_firm_id AND public.access_log_may_be_erased(created_at)),
    'ai_usage_events',          (SELECT count(*) FROM public.ai_usage_events
                                  WHERE firm_id = p_firm_id AND user_id IS NOT NULL AND public.access_log_may_be_erased(created_at))
  ) INTO v_due;

  IF p_apply THEN
    DELETE FROM public.personal_data_access_log WHERE id IN (
      SELECT id FROM public.personal_data_access_log WHERE firm_id = p_firm_id AND public.access_log_may_be_erased(created_at)
      ORDER BY created_at LIMIT p_at_most);
    GET DIAGNOSTICS v_n = ROW_COUNT;  v_erased := v_erased || jsonb_build_object('personal_data_access_log', v_n);

    DELETE FROM public.login_events WHERE id IN (
      SELECT id FROM public.login_events WHERE (firm_id = p_firm_id OR firm_id IS NULL) AND public.access_log_may_be_erased(created_at)
      ORDER BY created_at LIMIT p_at_most);
    GET DIAGNOSTICS v_n = ROW_COUNT;  v_erased := v_erased || jsonb_build_object('login_events', v_n);

    DELETE FROM public.login_sessions WHERE id IN (
      SELECT id FROM public.login_sessions
      WHERE firm_id = p_firm_id AND public.access_log_may_be_erased(GREATEST(last_seen_at, ended_at))
      ORDER BY last_seen_at LIMIT p_at_most);
    GET DIAGNOSTICS v_n = ROW_COUNT;  v_erased := v_erased || jsonb_build_object('login_sessions', v_n);

    DELETE FROM public.client_portal_sessions WHERE id IN (
      SELECT id FROM public.client_portal_sessions WHERE firm_id = p_firm_id AND public.access_log_may_be_erased(created_at)
      ORDER BY created_at LIMIT p_at_most);
    GET DIAGNOSTICS v_n = ROW_COUNT;  v_erased := v_erased || jsonb_build_object('client_portal_sessions', v_n);

    DELETE FROM public.practice_email_log WHERE id IN (
      SELECT id FROM public.practice_email_log WHERE firm_id = p_firm_id AND public.access_log_may_be_erased(created_at)
      ORDER BY created_at LIMIT p_at_most);
    GET DIAGNOSTICS v_n = ROW_COUNT;  v_erased := v_erased || jsonb_build_object('practice_email_log', v_n);

    UPDATE public.ai_usage_events SET user_id = NULL WHERE id IN (
      SELECT id FROM public.ai_usage_events
      WHERE firm_id = p_firm_id AND user_id IS NOT NULL AND public.access_log_may_be_erased(created_at)
      ORDER BY created_at LIMIT p_at_most);
    GET DIAGNOSTICS v_n = ROW_COUNT;  v_erased := v_erased || jsonb_build_object('ai_usage_events', v_n);
  END IF;

  RETURN jsonb_build_object(
    'in_force', (now() AT TIME ZONE 'Asia/Kolkata')::date >= public.access_log_erasure_from(),
    'in_force_from', public.access_log_erasure_from(), 'applied', p_apply, 'due', v_due, 'erased', v_erased);
END;
$$;

COMMENT ON FUNCTION public.erase_expired_access_logs(uuid, boolean, integer) IS
  'Migration 862 (POST-A-769). Counts one firm''s access and traffic logs past the year rule 8(3) of the DPDP Rules 2025 keeps them '
  'for, and erases them only when p_apply is true. The edit log (audit_log) is kept by another law and is not here.';

REVOKE ALL ON FUNCTION public.access_log_erasure_from() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.access_log_may_be_erased(timestamptz) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.erase_expired_access_logs(uuid, boolean, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.access_log_erasure_from() TO service_role;
GRANT EXECUTE ON FUNCTION public.access_log_may_be_erased(timestamptz) TO service_role;
GRANT EXECUTE ON FUNCTION public.erase_expired_access_logs(uuid, boolean, integer) TO service_role;

-- ── 2. the payslip email ───────────────────────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE public.payroll_employees
  ADD COLUMN IF NOT EXISTS payslip_email_enabled   BOOLEAN,
  ADD COLUMN IF NOT EXISTS payslip_email_chosen_at TIMESTAMPTZ;

ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_payslip_email_choice_is_dated;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_payslip_email_choice_is_dated
  CHECK ((payslip_email_enabled IS NULL) = (payslip_email_chosen_at IS NULL));

COMMENT ON COLUMN public.payroll_employees.payslip_email_enabled IS
  'POST-B-158, migration 862. Whether this employee is emailed when a payslip is ready, as they chose on the employee portal. NULL: they '
  'have not chosen, and an employee who uses the portal is emailed. The email holds a link and no figure.';
COMMENT ON COLUMN public.payroll_employees.payslip_email_chosen_at IS
  'POST-B-158, migration 862. When the employee made the choice in payslip_email_enabled.';

ALTER TABLE public.practice_email_log DROP CONSTRAINT IF EXISTS practice_email_log_recipient_kind_check;
ALTER TABLE public.practice_email_log ADD CONSTRAINT practice_email_log_recipient_kind_check
  CHECK (recipient_kind IN ('staff', 'client_contact', 'employee'));

ALTER TABLE public.email_outbox DROP CONSTRAINT IF EXISTS email_outbox_recipient_kind_check;
ALTER TABLE public.email_outbox ADD CONSTRAINT email_outbox_recipient_kind_check
  CHECK (recipient_kind IN ('staff', 'client_contact', 'employee'));

COMMIT;
