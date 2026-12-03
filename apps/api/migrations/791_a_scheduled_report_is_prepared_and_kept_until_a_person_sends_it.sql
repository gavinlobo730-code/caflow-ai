-- Migration 791: a scheduled report is prepared and kept until a person sends it (PRE-B-002, the sender's first part).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- `scheduled_reports` (migration 031) holds a report type, a frequency, a day and a list of addresses, and nothing has ever read it. The
-- owner decided on 9 October and 30 November 2026 that a schedule PREPARES its report on the due day, as PDF and Excel, into a list a CA
-- checks, and that nothing is mailed until a person presses Send. Two things in the database stood in the way:
--   * the table's CHECK allows only the five report names the old screen offered (P&L, balance sheet, GST, TDS and payroll summaries),
--     and the server makes a document of none of them, while the four it can make (trial balance, cash flow, receivables and payables
--     ageing: `domain/reporting/report_schedule.REPORT_KINDS`) cannot be stored at all;
--   * there was nowhere to keep a prepared report, the period it covers, whether it was sent and by whom, or the slots that fell due
--     while the instance slept, so a missed report would be silence.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
--   1. `scheduled_reports.report_type` takes the four kinds the server can make, ahead of the five it keeps for rows already stored
--      (the rule module refuses those five with its reason; one such row is in production, with no client, and stays as it is).
--   2. `scheduled_reports.counting_since`: the moment the schedule began to count its due dates. The rule asks it rather than
--      `created_at`, so a schedule switched off and on again, or changed, does not owe (and write down as missed) every slot from before:
--      a trigger moves it to now() when the schedule is switched on, or its report, client, frequency or day changes. A row older than this
--      migration counts from now(), because its earlier slots were never tracked and calling them missed would be a claim nobody can back.
--   3. `scheduled_report_runs`: one row per (schedule, period). Prepared, prepare failed, missed, sending, sent, send failed or dismissed; the files
--      that were prepared (a list of {format, path, filename, media_type, bytes}, the files themselves in Storage under the client's own
--      folder); to whom it was sent, by whom and when. `sending` is the claim a Send takes before it mails anybody, with the moment it
--      was taken, so a second press or a second person finds the run claimed instead of mailing it again.
--      A run is the record of what was prepared and to whom it was sent, so its schedule's key does NOT cascade: a schedule that has
--      prepared anything is switched off, not deleted. Deleting the client or the firm still removes both. Unique on (schedule, period), so a period is prepared once whatever runs twice.
--      A run names a schedule OF ITS OWN FIRM (a composite foreign key), a client of its own firm (`guard_client_firm`) and members of its
--      own firm (`guard_member_firm`).
--
-- SECURITY, the shape of migration 715: row security on, the firm isolation, the RESTRICTIVE assignment scope and the internal practice
-- Partner-only, and every privilege on the run table revoked from PUBLIC, anon and the signed-in role. Nothing signed in reads or writes it;
-- the API does, for the members the route has judged. The schedule table's own privileges are unchanged (the screen still writes it; moving
-- its writes behind the API is the sender's later part, shipped before any migration that takes the grant away).
--
-- DEPLOY ORDER: nothing reads the new table or column until the sender ships; the API and the screen work as before. The widened CHECK
-- refuses nothing that was allowed.
--
-- Idempotent. Reversible: 791_..._rollback.sql drops the run table (the record of prepared and sent reports is lost) and the column, and
-- puts back the five-name CHECK (refused while a row holds one of the four new names, which it says).

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

-- ── 1. the four reports the server can make ─────────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE public.scheduled_reports DROP CONSTRAINT IF EXISTS scheduled_reports_report_type_check;
ALTER TABLE public.scheduled_reports ADD CONSTRAINT scheduled_reports_report_type_check
  CHECK (report_type IN ('trial_balance', 'cash_flow', 'ar_ageing', 'ap_ageing',
                         'pl', 'balance_sheet', 'gst_summary', 'tds_summary', 'payroll_summary'));

-- A run names a schedule of its own firm through this key.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'scheduled_reports_id_firm') THEN
        ALTER TABLE public.scheduled_reports ADD CONSTRAINT scheduled_reports_id_firm UNIQUE (id, firm_id);
    END IF;
END $$;

-- ── 2. when the schedule began to count ─────────────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE public.scheduled_reports ADD COLUMN IF NOT EXISTS counting_since TIMESTAMPTZ;
UPDATE public.scheduled_reports SET counting_since = now() WHERE counting_since IS NULL;
ALTER TABLE public.scheduled_reports ALTER COLUMN counting_since SET DEFAULT now();
ALTER TABLE public.scheduled_reports ALTER COLUMN counting_since SET NOT NULL;

COMMENT ON COLUMN public.scheduled_reports.counting_since IS
  'PRE-B-002, migration 791. The moment the schedule began to count its due dates: set on insert, and moved to now() by a trigger when '
  'the schedule is switched on or its report, client, frequency or day changes. The first slot is the first due date strictly after the '
  'IST day of this moment (domain/reporting/report_schedule.plan_for).';

CREATE OR REPLACE FUNCTION public.scheduled_report_counts_from_now()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.counting_since := now();
    ELSIF (NEW.is_active IS TRUE AND OLD.is_active IS DISTINCT FROM TRUE)
       OR NEW.report_type IS DISTINCT FROM OLD.report_type
       OR NEW.client_id IS DISTINCT FROM OLD.client_id
       OR NEW.frequency IS DISTINCT FROM OLD.frequency
       OR NEW.day_of_month IS DISTINCT FROM OLD.day_of_month THEN
        NEW.counting_since := now();
    ELSE
        NEW.counting_since := OLD.counting_since;
    END IF;
    RETURN NEW;
END $$;

COMMENT ON FUNCTION public.scheduled_report_counts_from_now() IS
  'PRE-B-002, migration 791. Keeps scheduled_reports.counting_since: now() on insert and when the schedule is switched on or what it '
  'runs changes; otherwise unchanged, whatever an update sends.';

REVOKE ALL ON FUNCTION public.scheduled_report_counts_from_now() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS scheduled_reports_counting_since ON public.scheduled_reports;
CREATE TRIGGER scheduled_reports_counting_since
  BEFORE INSERT OR UPDATE ON public.scheduled_reports
  FOR EACH ROW EXECUTE FUNCTION public.scheduled_report_counts_from_now();

-- ── 3. the runs ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.scheduled_report_runs (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  schedule_id   UUID        NOT NULL,
  -- The client whose books the run is of, recorded on the run: a schedule could later be pointed at another client, and a run is not.
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  -- The report as it was when the run was made (`report_schedule.REPORT_KINDS` ids).
  report_type   TEXT        NOT NULL,
  -- `report_schedule.Period`: the key names the period for ever ('2026-09', '2026-27-Q2', '2026-27') and is what a run is unique on.
  period_key    TEXT        NOT NULL,
  period_label  TEXT        NOT NULL,
  period_start  DATE        NOT NULL,
  period_end    DATE        NOT NULL,
  due_on        DATE        NOT NULL,
  status        TEXT        NOT NULL,
  -- Why a run is not a prepared report (could not be prepared, missed, could not be sent), in the words the screen shows.
  problem       TEXT,
  -- [{format, path, filename, media_type, bytes}]: the files prepared, in Storage under `{firm}/{client}/scheduled-reports/`.
  files         JSONB       NOT NULL DEFAULT '[]'::jsonb,
  prepared_at   TIMESTAMPTZ,
  -- When a person pressed Send and the run was claimed for sending; a claim older than the send service's lease may be taken again.
  send_started_at TIMESTAMPTZ,
  -- The addresses the mail service ACCEPTED the report for, kept across a send that reached some and not others.
  sent_to       TEXT[]      NOT NULL DEFAULT '{}',
  sent_by       UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  sent_at       TIMESTAMPTZ,
  dismissed_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  dismissed_at  TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

  -- NOT cascading: a run is the record of what was prepared and to whom it was sent, so a schedule that has prepared anything is
  -- not deleted (it is switched off). Deleting the client or the firm still removes both, in the one statement that deletes them.
  CONSTRAINT scheduled_report_runs_schedule_of_its_firm
    FOREIGN KEY (schedule_id, firm_id) REFERENCES public.scheduled_reports (id, firm_id),
  CONSTRAINT scheduled_report_runs_one_per_period UNIQUE (schedule_id, period_key),
  CONSTRAINT scheduled_report_runs_status_is_known
    CHECK (status IN ('prepared', 'prepare_failed', 'missed', 'sending', 'sent', 'send_failed', 'dismissed')),
  CONSTRAINT scheduled_report_runs_period_is_a_stretch CHECK (period_start <= period_end),
  CONSTRAINT scheduled_report_runs_files_is_a_list CHECK (jsonb_typeof(files) = 'array'),
  -- A run that has a report to send or that was sent has its files and the moment they were prepared.
  CONSTRAINT scheduled_report_runs_a_report_has_its_files
    CHECK (status NOT IN ('prepared', 'sending', 'sent', 'send_failed') OR (jsonb_array_length(files) > 0 AND prepared_at IS NOT NULL)),
  -- A run being sent says since when, so a send that died part-way can be told from one in progress.
  CONSTRAINT scheduled_report_runs_sending_says_since
    CHECK (status <> 'sending' OR send_started_at IS NOT NULL),
  -- A run with no report says why.
  CONSTRAINT scheduled_report_runs_no_report_says_why
    CHECK (status NOT IN ('prepare_failed', 'missed', 'send_failed') OR (problem IS NOT NULL AND btrim(problem) <> '')),
  CONSTRAINT scheduled_report_runs_nothing_prepared_has_no_files
    CHECK (status NOT IN ('prepare_failed', 'missed') OR jsonb_array_length(files) = 0),
  CONSTRAINT scheduled_report_runs_sent_says_to_whom_and_when
    CHECK (status <> 'sent' OR (sent_at IS NOT NULL AND cardinality(sent_to) > 0)),
  CONSTRAINT scheduled_report_runs_dismissed_says_when
    CHECK (status <> 'dismissed' OR dismissed_at IS NOT NULL)
);

COMMENT ON TABLE public.scheduled_report_runs IS
  'PRE-B-002, migration 791. One scheduled report for one period: prepared (waiting for a person to send it), prepare_failed, missed, sending, '
  'sent, send_failed or dismissed, with the files prepared and who sent it to whom. Written and read by the API only.';

CREATE INDEX IF NOT EXISTS idx_scheduled_report_runs_firm_status
  ON public.scheduled_report_runs (firm_id, status, due_on DESC);
CREATE INDEX IF NOT EXISTS idx_scheduled_report_runs_client
  ON public.scheduled_report_runs (client_id);

ALTER TABLE public.scheduled_report_runs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "scheduled_report_runs_firm_isolation" ON public.scheduled_report_runs;
CREATE POLICY "scheduled_report_runs_firm_isolation" ON public.scheduled_report_runs
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "scheduled_report_runs_assignment_scope" ON public.scheduled_report_runs;
CREATE POLICY "scheduled_report_runs_assignment_scope" ON public.scheduled_report_runs
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "scheduled_report_runs_internal_partner_only" ON public.scheduled_report_runs;
CREATE POLICY "scheduled_report_runs_internal_partner_only" ON public.scheduled_report_runs
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

REVOKE ALL ON public.scheduled_report_runs FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.scheduled_report_runs TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.scheduled_report_runs');
    PERFORM public.guard_member_firm('public.scheduled_report_runs');
END $$;

-- ── what must hold ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
DO $$
DECLARE
    r text;
    verb text;
BEGIN
    FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
        FOREACH verb IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'] LOOP
            IF has_table_privilege(r, 'public.scheduled_report_runs', verb) THEN
                RAISE EXCEPTION 'migration 791: % still holds % on scheduled_report_runs', r, verb;
            END IF;
        END LOOP;
    END LOOP;
    IF NOT has_table_privilege('service_role', 'public.scheduled_report_runs', 'INSERT') THEN
        RAISE EXCEPTION 'migration 791: the API (service_role) cannot write scheduled_report_runs';
    END IF;
    IF EXISTS (SELECT 1 FROM public.scheduled_reports WHERE counting_since IS NULL) THEN
        RAISE EXCEPTION 'migration 791: a schedule has no counting_since';
    END IF;
END $$;

COMMIT;
