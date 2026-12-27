-- Migration 926: a member's figures count the work sent back from review and the hours spent on engagements with a budget (POST-B-344).
--
-- WHAT WAS MISSING (chosen by the owner on 29-11-2026)
--   Two of the measures he picked were named on the Team performance screen as not counted: how many filings came back from review, because nothing
--   recorded one, and hours against the engagement's budget, because an engagement had no budget. It has had one since migration 829.
--
-- WHAT THIS DOES
--   1. `compliance_records.review_returns`: how many times the obligation was sent back from Ready For Review to In Progress. It starts at nought for
--      every row, because the moves made before today were not counted anywhere and are not guessed; the screen says from when it counts.
--   2. `team_performance` is restated from migration 802, the only migration that defines it, with every figure it had unchanged and five more a member:
--      filings sent back and how many times, for the obligations due in the period that the member prepares; the minutes logged in the period on
--      engagements that have an hour budget, how many such engagements they worked on, and how many of those are over their budget.
--      The signature and the grant are unchanged, so a server that has not been updated yet reads what it read before.
--
-- WHO: the API alone, as 802 had it.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.compliance_records ADD COLUMN IF NOT EXISTS review_returns INTEGER NOT NULL DEFAULT 0;
ALTER TABLE public.compliance_records DROP CONSTRAINT IF EXISTS compliance_records_review_returns_check;
ALTER TABLE public.compliance_records ADD CONSTRAINT compliance_records_review_returns_check CHECK (review_returns >= 0);
COMMENT ON COLUMN public.compliance_records.review_returns IS
  'POST-B-344, migration 926. How many times this obligation was sent back from Ready For Review to In Progress, counted from 27-12-2026. Written by the API.';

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
    WHERE a.firm_id = p_firm_id
      AND (p_client_ids IS NULL OR a.client_id = ANY (p_client_ids))
    GROUP BY a.user_id
  ),
  on_clients AS (
    SELECT a.user_id AS member_id,
           count(*) FILTER (WHERE c.is_filed AND c.filed_date IS NOT NULL AND c.filed_date > c.due_date) AS client_filings_late,
           count(*) FILTER (WHERE c.is_overdue)                                                         AS client_filings_overdue
    FROM public.user_client_assignments a
    JOIN c ON c.client_id = a.client_id
    WHERE a.firm_id = p_firm_id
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

COMMENT ON FUNCTION public.team_performance(uuid, date, date, date, uuid[]) IS
  'POST-B-344, migrations 802 and 926. Each member of the firm''s tasks and obligations due in [p_from, p_to] (on time, late, done with no '
  'moment recorded, overdue on p_today, open, sent back from review), the median days obligations waited with them, minutes logged and how many of '
  'them on engagements with an hour budget, clients carried, and late or overdue filings on their assigned clients. p_client_ids NULL is no '
  'narrowing. Read by the API alone.';

REVOKE ALL ON FUNCTION public.team_performance(uuid, date, date, date, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.team_performance(uuid, date, date, date, uuid[]) TO service_role;

COMMIT;
