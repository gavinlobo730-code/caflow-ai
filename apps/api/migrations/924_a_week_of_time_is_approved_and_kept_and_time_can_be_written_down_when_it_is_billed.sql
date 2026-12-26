-- Migration 924: a member's week of time can be approved and is then kept as it is, and a write-down made when time is billed is recorded (POST-B-325).
--
-- WHAT WAS MISSING (decided by the owner on 29-11-2026)
--   An hour could be changed or deleted at any time after it was recorded: nothing held that a week had been looked at and agreed. And a Partner who
--   billed less than the time was worth had to change the draft invoice by hand, after which nothing said how much had been given up, or why.
--
-- WHAT THIS DOES
--   1. `timesheet_weeks`: one row per member per week, a Monday to a Sunday of INDIAN days, from the day the member sends the week in. No row is a week
--      nobody has sent. `open` is one the member took back, `returned` one an approver sent back with a reason, `submitted` waits for an approver and
--      `approved` is agreed, with the minutes it held that day. The API writes it alone.
--   2. A trigger on `time_entries` keeps the time in a week that is submitted or approved: no entry is added to it, taken out of it, or changed in
--      whose, for whom, what, when, how long or whether it is billable. Two things may still change, because neither is the time: the invoice that
--      bills an entry (`billed_invoice_id`), and a rate on an entry that has none. The API asks first and says it in words; this is what holds when two
--      requests cross. A firm's permanent delete runs with triggers off, as before (817, 822).
--   3. `time_write_downs`: that an invoice of time asks for less than the time was worth, what it was worth, and the practice's own reason, which is never
--      printed. HOW MUCH LESS is not stored: it is the invoice's own discount, read from the invoice, so a draft whose discount a Partner changes cannot
--      disagree with it. The row goes with the draft when the draft is deleted.
--   4. `timesheet_week_totals`: each member's finished time between two moments, summed in the database, for the approver's list of a week. Its twin is
--      `domain/practice/timesheet.totals`.
--   5. Two more words for a bell notice: `timesheet` and `engagement_budget`.
--
-- WHO MAY TOUCH THEM: the API alone. Nobody signed in holds a privilege on either table; the row policies of the second are the second lock.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.timesheet_weeks (
    id               UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    user_id          UUID        NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    week_start       DATE        NOT NULL,
    status           TEXT        NOT NULL,
    submitted_at     TIMESTAMPTZ,
    decided_at       TIMESTAMPTZ,
    decided_by       UUID        REFERENCES public.users(id) ON DELETE SET NULL,
    -- Why a week was sent back. The approver's words to the member.
    note             TEXT,
    -- What the week held when it was approved. NULL until then.
    minutes          INTEGER,
    billable_minutes INTEGER,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT timesheet_weeks_starts_on_a_monday CHECK (extract(isodow FROM week_start) = 1),
    CONSTRAINT timesheet_weeks_status_check CHECK (status IN ('open', 'submitted', 'approved', 'returned')),
    CONSTRAINT timesheet_weeks_note_check CHECK (note IS NULL OR char_length(btrim(note)) BETWEEN 1 AND 500),
    CONSTRAINT timesheet_weeks_submitted_says_when CHECK (status <> 'submitted' OR submitted_at IS NOT NULL),
    CONSTRAINT timesheet_weeks_returned_says_why CHECK (status <> 'returned' OR note IS NOT NULL),
    CONSTRAINT timesheet_weeks_approved_says_what CHECK (
        status <> 'approved' OR (decided_at IS NOT NULL AND minutes IS NOT NULL AND billable_minutes IS NOT NULL)),
    CONSTRAINT timesheet_weeks_minutes_check CHECK (minutes IS NULL OR (minutes >= 0 AND billable_minutes BETWEEN 0 AND minutes)),
    CONSTRAINT timesheet_weeks_one_a_member_a_week UNIQUE (firm_id, user_id, week_start)
);
CREATE INDEX IF NOT EXISTS idx_timesheet_weeks_waiting ON public.timesheet_weeks (firm_id, week_start) WHERE status = 'submitted';

COMMENT ON TABLE public.timesheet_weeks IS
    'POST-B-325, migration 924. A member''s week of time (Monday to Sunday, Indian days) once it is sent for approval. Submitted and approved weeks keep '
    'their time entries as they are (trigger a_kept_week_keeps_its_time). Written by the API only.';

CREATE TABLE IF NOT EXISTS public.time_write_downs (
    id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id            UUID        NOT NULL REFERENCES public.firms(id)                 ON DELETE CASCADE,
    client_id          UUID        NOT NULL REFERENCES public.clients(id)               ON DELETE CASCADE,
    invoice_id         UUID        NOT NULL REFERENCES public.client_sales_invoices(id) ON DELETE CASCADE,
    -- What the chosen entries were worth at their own rates when the draft was made.
    worth_paise        BIGINT      NOT NULL,
    reason             TEXT        NOT NULL,
    created_by         UUID        REFERENCES public.users(id) ON DELETE SET NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT time_write_downs_worth_check CHECK (worth_paise > 0),
    CONSTRAINT time_write_downs_reason_check CHECK (char_length(btrim(reason)) BETWEEN 1 AND 500),
    CONSTRAINT time_write_downs_one_an_invoice UNIQUE (invoice_id)
);
CREATE INDEX IF NOT EXISTS idx_time_write_downs_client ON public.time_write_downs (firm_id, client_id, created_at);

COMMENT ON TABLE public.time_write_downs IS
    'POST-B-325, migration 924. An invoice of the practice that asks for less than the time on it was worth, and the practice''s own reason. How much less '
    'is the invoice''s own discount_paise. `client_id` is the client whose time it was; the invoice is the practice''s. Written by the API only; never printed.';

ALTER TABLE public.timesheet_weeks  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.time_write_downs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "time_write_downs_firm_isolation" ON public.time_write_downs;
CREATE POLICY "time_write_downs_firm_isolation" ON public.time_write_downs
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "time_write_downs_assignment_scope" ON public.time_write_downs;
CREATE POLICY "time_write_downs_assignment_scope" ON public.time_write_downs
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "time_write_downs_internal_partner_only" ON public.time_write_downs;
CREATE POLICY "time_write_downs_internal_partner_only" ON public.time_write_downs
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "time_write_downs_ro_insert" ON public.time_write_downs;
CREATE POLICY "time_write_downs_ro_insert" ON public.time_write_downs
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "time_write_downs_ro_update" ON public.time_write_downs;
CREATE POLICY "time_write_downs_ro_update" ON public.time_write_downs
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "time_write_downs_ro_delete" ON public.time_write_downs;
CREATE POLICY "time_write_downs_ro_delete" ON public.time_write_downs
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.timesheet_weeks, public.time_write_downs FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.timesheet_weeks, public.time_write_downs TO service_role;

DO $$
BEGIN
    PERFORM public.guard_member_firm('public.timesheet_weeks');
    PERFORM public.guard_client_firm('public.time_write_downs');
    PERFORM public.guard_member_firm('public.time_write_downs');
END $$;

-- Who changed a row and when, as on every table a decision is written in.
DROP TRIGGER IF EXISTS trg_audit_capture ON public.timesheet_weeks;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.timesheet_weeks
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();
DROP TRIGGER IF EXISTS trg_audit_capture ON public.time_write_downs;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.time_write_downs
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

-- A week that is submitted or approved keeps its time.
CREATE OR REPLACE FUNCTION public.a_kept_week_keeps_its_time() RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
    v_status text;
BEGIN
    IF TG_OP = 'UPDATE'
       AND NEW.firm_id IS NOT DISTINCT FROM OLD.firm_id AND NEW.user_id IS NOT DISTINCT FROM OLD.user_id
       AND NEW.client_id IS NOT DISTINCT FROM OLD.client_id AND NEW.engagement_id IS NOT DISTINCT FROM OLD.engagement_id
       AND NEW.task_id IS NOT DISTINCT FROM OLD.task_id AND NEW.description IS NOT DISTINCT FROM OLD.description
       AND NEW.started_at IS NOT DISTINCT FROM OLD.started_at AND NEW.ended_at IS NOT DISTINCT FROM OLD.ended_at
       AND NEW.duration_minutes IS NOT DISTINCT FROM OLD.duration_minutes AND NEW.is_billable IS NOT DISTINCT FROM OLD.is_billable
       -- A rate is the price and not the time: an entry with none may be given one, and one it has is not changed.
       AND (NEW.billable_rate_paise IS NOT DISTINCT FROM OLD.billable_rate_paise OR (OLD.billable_rate_paise IS NULL AND OLD.hourly_rate_paise IS NULL))
       AND (NEW.hourly_rate_paise IS NOT DISTINCT FROM OLD.hourly_rate_paise OR (OLD.billable_rate_paise IS NULL AND OLD.hourly_rate_paise IS NULL))
    THEN
        RETURN NEW;
    END IF;
    -- FOR SHARE: a decision on the week waits for this entry, and this entry for a decision already being made.
    IF TG_OP <> 'INSERT' THEN
        SELECT w.status INTO v_status FROM public.timesheet_weeks w
         WHERE w.firm_id = OLD.firm_id AND w.user_id = OLD.user_id
           AND w.week_start = date_trunc('week', OLD.started_at AT TIME ZONE 'Asia/Kolkata')::date FOR SHARE;
        IF v_status IN ('submitted', 'approved') THEN
            RAISE EXCEPTION 'This time is in a week that has been sent for approval or approved, so it cannot be changed.'
                USING ERRCODE = 'P0001', HINT = 'timesheet_week_kept';
        END IF;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        SELECT w.status INTO v_status FROM public.timesheet_weeks w
         WHERE w.firm_id = NEW.firm_id AND w.user_id = NEW.user_id
           AND w.week_start = date_trunc('week', NEW.started_at AT TIME ZONE 'Asia/Kolkata')::date FOR SHARE;
        IF v_status IN ('submitted', 'approved') THEN
            RAISE EXCEPTION 'That day is in a week that has been sent for approval or approved, so no time can be added to it.'
                USING ERRCODE = 'P0001', HINT = 'timesheet_week_kept';
        END IF;
        RETURN NEW;
    END IF;
    RETURN OLD;
END;
$function$;
REVOKE ALL ON FUNCTION public.a_kept_week_keeps_its_time() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS a_kept_week_keeps_its_time ON public.time_entries;
CREATE TRIGGER a_kept_week_keeps_its_time BEFORE INSERT OR UPDATE OR DELETE ON public.time_entries
    FOR EACH ROW EXECUTE FUNCTION public.a_kept_week_keeps_its_time();

-- Each member's FINISHED time that began in [from, to), as `time_entry_summary` (586) counts it, one row a member: a timer still running is counted apart.
-- `client_ids` are the clients the time names, so the API can ask whether an approver reaches every one of them.
CREATE OR REPLACE FUNCTION public.timesheet_week_totals(p_firm uuid, p_from timestamptz, p_to timestamptz)
RETURNS TABLE (user_id uuid, minutes bigint, billable_minutes bigint, entries bigint, running bigint, unpriced bigint, client_ids uuid[])
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_catalog
AS $fn$
    SELECT e.user_id,
           COALESCE(sum(e.duration_minutes) FILTER (WHERE e.ended_at IS NOT NULL), 0)::bigint,
           COALESCE(sum(e.duration_minutes) FILTER (WHERE e.ended_at IS NOT NULL AND e.is_billable), 0)::bigint,
           count(*) FILTER (WHERE e.ended_at IS NOT NULL AND e.duration_minutes IS NOT NULL),
           count(*) FILTER (WHERE e.ended_at IS NULL),
           count(*) FILTER (WHERE e.ended_at IS NOT NULL AND e.duration_minutes > 0 AND e.is_billable
                              AND e.billable_rate_paise IS NULL AND e.hourly_rate_paise IS NULL),
           COALESCE(array_agg(DISTINCT e.client_id ORDER BY e.client_id) FILTER (WHERE e.client_id IS NOT NULL), '{}'::uuid[])
      FROM public.time_entries e
     WHERE e.firm_id = p_firm AND e.started_at >= p_from AND e.started_at < p_to
     GROUP BY e.user_id
     ORDER BY e.user_id;
$fn$;
COMMENT ON FUNCTION public.timesheet_week_totals(uuid, timestamptz, timestamptz) IS
    'POST-B-325, migration 924. Each member''s finished time that began in [from, to), for the approver''s list of a week. Twin: domain/practice/timesheet.totals. The API''s alone.';
REVOKE ALL ON FUNCTION public.timesheet_week_totals(uuid, timestamptz, timestamptz) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.timesheet_week_totals(uuid, timestamptz, timestamptz) TO service_role;

ALTER TABLE public.notifications DROP CONSTRAINT IF EXISTS notifications_type_check;
ALTER TABLE public.notifications
    ADD CONSTRAINT notifications_type_check CHECK (type IN (
        'task_assigned', 'risk_detected', 'document_processed',
        'compliance_due', 'ai_recommendation', 'status_changed',
        'task_reassigned', 'due_soon', 'overdue', 'task_overdue',
        'recurring_generated',
        'workflow',
        'portal_message',
        -- migration 765: a login that already had a live session signed in on another device
        'second_device',
        -- migration 828: a member mentioned in a comment on a task
        'task_mention',
        -- migration 878: the firm's AI use has reached the level it asked to be told at
        'ai_allowance',
        -- migration 924: a week of time sent, approved or sent back; an engagement's budget reached or passed
        'timesheet', 'engagement_budget'
    ));
COMMENT ON CONSTRAINT notifications_type_check ON public.notifications IS
    'Superset of migration 878''s list (which was a superset of 828''s, 765''s, 450''s, 157''s and 122''s). The next widening must extend THIS list, found '
    'by number, not re-derive it. Migration 924 added timesheet and engagement_budget.';

COMMIT;
