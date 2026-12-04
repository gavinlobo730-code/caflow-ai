-- Migration 802: each team member's work for a period is counted in the database (POST-B-344).
--
-- WHAT THE OWNER DECIDED (29-11-2026)
--   A Partner tracks each team member's performance: tasks done on time against late and still overdue; returns and filings
--   prepared and filed, and how many came back from review; hours logged against the engagement's budget; how long work waits
--   with the member; and late filings on the member's assigned clients. Each is a plain figure; there is no combined score.
--
-- WHY A FUNCTION
--   A period's figures for the whole firm sit over every task, obligation and time entry in it. The rule in CLAUDE.md is that a
--   figure summed over rows is summed where the rows are and what crosses the wire is the size of the answer (one row per member).
--
-- WHAT IT COUNTS, per member of the firm, for the tasks and obligations DUE in the period and the time LOGGED in it:
--   * tasks (the assignee is `assignee_id`, or `assigned_to` where that is empty, as the workload screen reads it): done on time
--     (completed on or before the due day, the day of completion read in India), done late, done with no completion moment
--     recorded (kept apart, never counted as on time), still overdue (not done and due before `p_today`), and open and not yet due;
--   * obligations the member prepares (`preparer_id`, or `assigned_to` where that is empty): filed on time (a filing state, the
--     filing date on or before the due date), filed late, filed with no filing date recorded (kept apart), not required, still
--     overdue (the one rule of `domain/practice/compliance_overdue`: not settled, and moved to Overdue by hand or due before
--     `p_today`), and open and not yet due;
--   * how long work waited with the member: for obligations assigned to them and completed in the period with both moments
--     recorded, the median number of days from assignment to completion, how many were measured, and how many could not be;
--   * minutes logged in the period (a time entry's start, read in India);
--   * clients carried (assignments held today);
--   * on the member's assigned clients, obligations due in the period that were filed late or are still overdue.
--   `p_today` is passed by the caller (the Indian day, `ist_today()`), never read off the server's clock. `p_client_ids` NULL is
--   no narrowing; an empty array is no client at all.
--
-- WHAT IT DOES NOT COUNT, because nothing records it: how many returns came back from review, an engagement's hour budget (the
--   budgets are POST-B-325), and what a late filing cost in fee and interest. The API names each as not available.
--
-- WHO: the API alone, with its service-role client, naming the firm. Nothing is granted to the signed-in or anonymous roles.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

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
           r.filed_date, r.assigned_at, r.completed_at,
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
           count(*) FILTER (WHERE NOT is_filed AND NOT not_required AND NOT is_overdue)         AS filings_open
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
           'wait_measured', COALESCE(w.measured, 0), 'wait_unmeasured', COALESCE(w.unmeasured, 0),
           'wait_median_days', CASE WHEN w.median_days IS NULL THEN NULL ELSE round(w.median_days::numeric, 1) END,
           'minutes_logged', COALESCE(l.minutes_logged, 0), 'clients_carried', COALESCE(ca.clients_carried, 0),
           'client_filings_late', COALESCE(oc.client_filings_late, 0),
           'client_filings_overdue', COALESCE(oc.client_filings_overdue, 0)
         ) ORDER BY lower(COALESCE(m.full_name, m.email, '')), m.id), '[]'::jsonb)
  FROM members m
  LEFT JOIN tasks_by tb ON tb.member_id = m.id
  LEFT JOIN filings_by fb ON fb.member_id = m.id
  LEFT JOIN waits w ON w.member_id = m.id
  LEFT JOIN logged l ON l.member_id = m.id
  LEFT JOIN carried ca ON ca.member_id = m.id
  LEFT JOIN on_clients oc ON oc.member_id = m.id
$$;

COMMENT ON FUNCTION public.team_performance(uuid, date, date, date, uuid[]) IS
  'POST-B-344, migration 802. Each member of the firm''s tasks and obligations due in [p_from, p_to] (on time, late, done with no '
  'moment recorded, overdue on p_today, open), the median days obligations waited with them, minutes logged, clients carried, and '
  'late or overdue filings on their assigned clients. p_client_ids NULL is no narrowing. Read by the API alone.';

REVOKE ALL ON FUNCTION public.team_performance(uuid, date, date, date, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.team_performance(uuid, date, date, date, uuid[]) TO service_role;

COMMIT;
