-- 1000 · AN ASSIGNMENT CAN HAVE A LAST DAY, AND ENDS BY ITSELF (POST-B-043, part 1 of 3; the owner's decision of 1-12-2026).
--
-- WHY. A person is given a client for a busy season, for somebody's leave or for one job, and keeps the client until a Partner remembers to take
-- it away. A Partner may now write the last day when they give the client, and nobody has to remember.
--
-- WHAT. `user_client_assignments.ends_on` is the last day the assignment is good, a day of the Indian calendar and included; NULL has no end, which
-- is every row before this. ONE function says whether a row still counts, `assignment_is_live`, and the five functions that read the table ask it:
-- the two every row policy is written on (`can_access_client`, `my_assigned_client_ids`), the read-only list (`my_read_only_client_ids`), and
-- the two that count a member's clients (`team_performance`, `team_late_filings`). The API's own reads ask the same rule in Python
-- (`domain/identity/assignment_term.py`), and `tests/test_1000_an_assignment_can_have_a_last_day_pg.py` holds the two together.
--
-- AN ENDED ROW IS KEPT. It says who had the client and until when, the screen lists it as ended, and giving the client again clears or moves the
-- day. The row grants nothing. The five functions are 958's (three of them), 926's and 961's whole definitions with that one line added, and a
-- test holds each to its ancestor.
--
-- A notice kind of its own ('assignment_ending') tells the member a few days before and on the day after.
--
-- ROLLBACK: 1000_an_assignment_can_have_a_last_day_rollback.sql. Every ended assignment comes back to life on rollback, so end them by hand first.

BEGIN;

ALTER TABLE public.user_client_assignments ADD COLUMN IF NOT EXISTS ends_on DATE;
COMMENT ON COLUMN public.user_client_assignments.ends_on IS
  'Migration 1000 (POST-B-043). The last day, by the Indian calendar and included, on which this assignment gives the member the client. NULL: no end. An ended row is kept and grants nothing; public.assignment_is_live is the one rule.';

CREATE OR REPLACE FUNCTION public.assignment_is_live(p_ends_on date)
RETURNS boolean
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $$
  SELECT p_ends_on IS NULL OR p_ends_on >= (now() AT TIME ZONE 'Asia/Kolkata')::date
$$;
COMMENT ON FUNCTION public.assignment_is_live(date) IS
  'Migration 1000 (POST-B-043). Whether an assignment with this last day still counts: the day is included and is the Indian one. The Python twin is domain/identity/assignment_term.is_live.';
REVOKE ALL ON FUNCTION public.assignment_is_live(date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.assignment_is_live(date) TO service_role;

CREATE OR REPLACE FUNCTION public.can_access_client(p_client_id text)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
  SELECT
    p_client_id IS NULL
    OR COALESCE(public.get_my_role() = 'Partner', FALSE)
    OR EXISTS (
      SELECT 1
        FROM public.user_client_assignments a
        JOIN public.clients c ON c.id = a.client_id AND c.firm_id = a.firm_id AND NOT c.is_internal
       WHERE a.user_id = public.get_my_user_id()
         AND a.firm_id = public.get_my_firm_id()
         AND a.client_id::text = p_client_id
         AND public.assignment_is_live(a.ends_on)
    );
$$;

CREATE OR REPLACE FUNCTION public.my_assigned_client_ids()
RETURNS SETOF text
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
  SELECT a.client_id::text
    FROM public.user_client_assignments a
    JOIN public.clients c ON c.id = a.client_id AND c.firm_id = a.firm_id AND NOT c.is_internal
   WHERE a.user_id = (SELECT public.get_my_user_id())
     AND a.firm_id = (SELECT public.get_my_firm_id())
     AND public.assignment_is_live(a.ends_on)
$$;

CREATE OR REPLACE FUNCTION public.my_read_only_client_ids()
RETURNS SETOF text
LANGUAGE sql
STABLE SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $$
  SELECT a.client_id::text
    FROM public.user_client_assignments a
    JOIN public.clients c ON c.id = a.client_id AND c.firm_id = a.firm_id
   WHERE a.user_id = (SELECT public.get_my_user_id())
     AND a.firm_id = (SELECT public.get_my_firm_id())
     AND a.access = 'read_only'
     AND public.assignment_is_live(a.ends_on)
     AND COALESCE((SELECT public.get_my_role()) <> 'Partner', true)
$$;

CREATE OR REPLACE FUNCTION public.team_performance(p_firm_id uuid, p_from date, p_to date, p_today date,
                                                   p_client_ids uuid[] DEFAULT NULL)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
  WITH members AS (
    SELECT u.id, u.full_name, u.email, u.role, COALESCE(u.is_active, true) AS is_active
    FROM public.users u
    WHERE u.firm_id = p_firm_id
  ),
  t AS (
    SELECT COALESCE(k.assignee_id, k.assigned_to) AS member_id, k.status, k.due_date,
           (k.completed_at AT TIME ZONE 'Asia/Kolkata')::date AS done_on
    FROM public.tasks k
    WHERE k.firm_id = p_firm_id AND k.deleted_at IS NULL
      AND k.due_date BETWEEN p_from AND p_to
      AND (p_client_ids IS NULL OR k.client_id = ANY (p_client_ids))
  ),
  tasks_by AS (
    SELECT member_id,
           count(*)                                                                         AS tasks_due,
           count(*) FILTER (WHERE status = 'completed' AND done_on IS NOT NULL AND done_on <= due_date) AS tasks_on_time,
           count(*) FILTER (WHERE status = 'completed' AND done_on IS NOT NULL AND done_on > due_date)  AS tasks_late,
           count(*) FILTER (WHERE status = 'completed' AND done_on IS NULL)                  AS tasks_done_when_unrecorded,
           count(*) FILTER (WHERE status IS DISTINCT FROM 'completed' AND due_date < p_today)  AS tasks_overdue,
           count(*) FILTER (WHERE status IS DISTINCT FROM 'completed' AND due_date >= p_today) AS tasks_open
    FROM t WHERE member_id IS NOT NULL GROUP BY member_id
  ),
  c AS (
    SELECT r.client_id, COALESCE(r.preparer_id, r.assigned_to) AS preparer, r.assigned_to, r.status, r.due_date,
           r.filed_date, r.assigned_at, r.completed_at, r.review_returns,
           (r.status IN ('Filed', 'Completed'))                                           AS is_filed,
           (r.status = 'Not Required')                                                    AS not_required,
           (r.status NOT IN ('Filed', 'Completed', 'Not Required')
            AND (r.status = 'Overdue' OR r.due_date < p_today))                           AS is_overdue
    FROM public.compliance_records r
    WHERE r.firm_id = p_firm_id AND r.deleted_at IS NULL
      AND r.due_date BETWEEN p_from AND p_to
      AND (p_client_ids IS NULL OR r.client_id = ANY (p_client_ids))
  ),
  filings_by AS (
    SELECT preparer AS member_id,
           count(*)                                                                         AS filings_due,
           count(*) FILTER (WHERE is_filed AND filed_date IS NOT NULL AND filed_date <= due_date) AS filings_on_time,
           count(*) FILTER (WHERE is_filed AND filed_date IS NOT NULL AND filed_date > due_date)  AS filings_late,
           count(*) FILTER (WHERE is_filed AND filed_date IS NULL)                            AS filings_filed_undated,
           count(*) FILTER (WHERE not_required)                                               AS filings_not_required,
           count(*) FILTER (WHERE is_overdue)                                                  AS filings_overdue,
           count(*) FILTER (WHERE NOT is_filed AND NOT not_required AND NOT is_overdue)         AS filings_open,
           count(*) FILTER (WHERE review_returns > 0)                                           AS filings_sent_back,
           COALESCE(sum(review_returns), 0)::bigint                                             AS times_sent_back
    FROM c WHERE preparer IS NOT NULL GROUP BY preparer
  ),
  waits AS (
    SELECT r.assigned_to AS member_id,
           count(*) FILTER (WHERE r.assigned_at IS NOT NULL AND r.completed_at >= r.assigned_at) AS measured,
           count(*) FILTER (WHERE r.assigned_at IS NULL OR r.completed_at < r.assigned_at)        AS unmeasured,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM (r.completed_at - r.assigned_at)) / 86400.0)
             FILTER (WHERE r.assigned_at IS NOT NULL AND r.completed_at >= r.assigned_at)          AS median_days
    FROM public.compliance_records r
    WHERE r.firm_id = p_firm_id AND r.deleted_at IS NULL AND r.assigned_to IS NOT NULL
      AND r.completed_at IS NOT NULL
      AND (r.completed_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN p_from AND p_to
      AND (p_client_ids IS NULL OR r.client_id = ANY (p_client_ids))
    GROUP BY r.assigned_to
  ),
  logged AS (
    SELECT e.user_id AS member_id, COALESCE(sum(e.duration_minutes), 0)::bigint AS minutes_logged
    FROM public.time_entries e
    WHERE e.firm_id = p_firm_id
      AND (e.started_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN p_from AND p_to
      AND (p_client_ids IS NULL OR e.client_id = ANY (p_client_ids))
    GROUP BY e.user_id
  ),
  -- An engagement's hour budget is for the engagement and not for a year, so whether it is over is measured on ALL its time (the rule
  -- of `domain/practice/engagement_budget.burn`: used is over when it is MORE than the budget), and the member's hours are the period's.
  budgets AS (
    SELECT f.id, f.budget_minutes,
           (SELECT COALESCE(sum(u.duration_minutes), 0) FROM public.time_entries u
             WHERE u.firm_id = p_firm_id AND u.engagement_id = f.id) > f.budget_minutes AS is_over
    FROM public.fee_engagements f
    WHERE f.firm_id = p_firm_id AND f.budget_minutes IS NOT NULL
      AND (p_client_ids IS NULL OR f.client_id = ANY (p_client_ids))
  ),
  budgeted AS (
    SELECT e.user_id AS member_id, COALESCE(sum(e.duration_minutes), 0)::bigint AS minutes_on_budgets,
           count(DISTINCT b.id) AS budgets_worked, count(DISTINCT b.id) FILTER (WHERE b.is_over) AS budgets_over
    FROM public.time_entries e
    JOIN budgets b ON b.id = e.engagement_id
    WHERE e.firm_id = p_firm_id
      AND (e.started_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN p_from AND p_to
    GROUP BY e.user_id
  ),
  carried AS (
    SELECT a.user_id AS member_id, count(DISTINCT a.client_id) AS clients_carried
    FROM public.user_client_assignments a
    WHERE a.firm_id = p_firm_id AND public.assignment_is_live(a.ends_on)
      AND (p_client_ids IS NULL OR a.client_id = ANY (p_client_ids))
    GROUP BY a.user_id
  ),
  on_clients AS (
    SELECT a.user_id AS member_id,
           count(*) FILTER (WHERE c.is_filed AND c.filed_date IS NOT NULL AND c.filed_date > c.due_date) AS client_filings_late,
           count(*) FILTER (WHERE c.is_overdue)                                                         AS client_filings_overdue
    FROM public.user_client_assignments a
    JOIN c ON c.client_id = a.client_id
    WHERE a.firm_id = p_firm_id AND public.assignment_is_live(a.ends_on)
    GROUP BY a.user_id
  )
  SELECT COALESCE(jsonb_agg(jsonb_build_object(
           'user_id', m.id::text, 'name', m.full_name, 'email', m.email, 'role', m.role, 'is_active', m.is_active,
           'tasks_due', COALESCE(tb.tasks_due, 0), 'tasks_on_time', COALESCE(tb.tasks_on_time, 0),
           'tasks_late', COALESCE(tb.tasks_late, 0), 'tasks_done_when_unrecorded', COALESCE(tb.tasks_done_when_unrecorded, 0),
           'tasks_overdue', COALESCE(tb.tasks_overdue, 0), 'tasks_open', COALESCE(tb.tasks_open, 0),
           'filings_due', COALESCE(fb.filings_due, 0), 'filings_on_time', COALESCE(fb.filings_on_time, 0),
           'filings_late', COALESCE(fb.filings_late, 0), 'filings_filed_undated', COALESCE(fb.filings_filed_undated, 0),
           'filings_not_required', COALESCE(fb.filings_not_required, 0), 'filings_overdue', COALESCE(fb.filings_overdue, 0),
           'filings_open', COALESCE(fb.filings_open, 0),
           'filings_sent_back', COALESCE(fb.filings_sent_back, 0), 'times_sent_back', COALESCE(fb.times_sent_back, 0),
           'wait_measured', COALESCE(w.measured, 0), 'wait_unmeasured', COALESCE(w.unmeasured, 0),
           'wait_median_days', CASE WHEN w.median_days IS NULL THEN NULL ELSE round(w.median_days::numeric, 1) END,
           'minutes_logged', COALESCE(l.minutes_logged, 0), 'minutes_on_budgets', COALESCE(bg.minutes_on_budgets, 0),
           'budgets_worked', COALESCE(bg.budgets_worked, 0), 'budgets_over', COALESCE(bg.budgets_over, 0), 'clients_carried', COALESCE(ca.clients_carried, 0),
           'client_filings_late', COALESCE(oc.client_filings_late, 0),
           'client_filings_overdue', COALESCE(oc.client_filings_overdue, 0)
         ) ORDER BY lower(COALESCE(m.full_name, m.email, '')), m.id), '[]'::jsonb)
  FROM members m
  LEFT JOIN tasks_by tb ON tb.member_id = m.id
  LEFT JOIN filings_by fb ON fb.member_id = m.id
  LEFT JOIN waits w ON w.member_id = m.id
  LEFT JOIN logged l ON l.member_id = m.id
  LEFT JOIN budgeted bg ON bg.member_id = m.id
  LEFT JOIN carried ca ON ca.member_id = m.id
  LEFT JOIN on_clients oc ON oc.member_id = m.id
$$;

CREATE OR REPLACE FUNCTION public.team_late_filings(p_firm_id uuid, p_from date, p_to date, p_client_ids uuid[] DEFAULT NULL)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
  WITH late AS (
    SELECT r.id, r.client_id, r.obligation_type, r.period_label, r.period_start, r.period_end, r.due_date, r.filed_date, r.closing_tds_challan_ids
    FROM public.compliance_records r
    WHERE r.firm_id = p_firm_id AND r.deleted_at IS NULL
      AND r.due_date BETWEEN p_from AND p_to
      AND r.status IN ('Filed', 'Completed') AND r.filed_date > r.due_date
      AND (p_client_ids IS NULL OR r.client_id = ANY (p_client_ids))
  ),
  carried AS (
    SELECT a.client_id, jsonb_agg(DISTINCT a.user_id::text) AS members
    FROM public.user_client_assignments a
    WHERE a.firm_id = p_firm_id AND a.client_id IN (SELECT client_id FROM late) AND public.assignment_is_live(a.ends_on)
    GROUP BY a.client_id
  )
  SELECT COALESCE(jsonb_agg(jsonb_build_object(
           'id', l.id, 'client_id', l.client_id, 'client_name', k.client_name, 'entity_type', k.entity_type, 'obligation_type', l.obligation_type,
           'period_label', l.period_label, 'period_start', l.period_start, 'period_end', l.period_end, 'due_date', l.due_date, 'filed_date', l.filed_date,
           'closing_tds_challan_ids', l.closing_tds_challan_ids, 'members', c.members)
           ORDER BY l.due_date, k.client_name, l.id), '[]'::jsonb)
  FROM late l
  JOIN carried c ON c.client_id = l.client_id
  JOIN public.clients k ON k.id = l.client_id AND k.firm_id = p_firm_id;
$$;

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
        -- migration 924: a week of time sent, approved or sent back; an engagement's budget reached
        'timesheet', 'engagement_budget',
        -- migration 1000: a client given for a time is about to be taken away by itself, or has been
        'assignment_ending'
    ));
COMMENT ON CONSTRAINT notifications_type_check ON public.notifications IS
    'Superset of migration 924''s list (itself a superset of 878''s and the lists before it). The next widening must extend THIS list, found by number, not re-derive it. Migration 1000 added assignment_ending.';

CREATE INDEX IF NOT EXISTS idx_user_client_assignments_ends_on ON public.user_client_assignments (firm_id, ends_on) WHERE ends_on IS NOT NULL;

COMMIT;
