-- 1001 · A TEAM HAS CLIENTS, AND A MANAGER WHO LEADS ONE GIVES ONLY CLIENTS OF THEIR OWN (POST-B-043, part 3 of 3; the owner's decision of 1-12-2026).
--
-- WHY. A client is given to people one by one. A practice works in teams: five people look after the same forty clients, somebody joins, somebody leaves, and
-- each change is forty ticks. And only a Partner could give a client at all, so a Manager who runs the work of four juniors asked a Partner for every one.
--
-- WHAT. Three tables: a team (with whoever leads it), its members, and its clients, each client with the same two terms an assignment has: to work on or to
-- look at (`access`), and a last day. A member of the team has the team's clients for as long as they are in it and the team has them.
--
-- ONE VIEW SAYS WHO HAS A CLIENT, `who_has_a_client`: one row for each member and client, by the member's own assignment or through a team. A member's OWN live
-- assignment decides over their teams' (so a Partner who made a client view-only for one person has done so whatever the team has); between teams the wider
-- access stands, for as long as the team that gives it has the client. It leaves out what has ended and the firm's own practice. The five functions that asked the assignments ask the view: 1000's
-- whole definitions with the table replaced, and a test holds each to that. The API asks the same view.
--
-- WHO GAVE IT is kept: `user_client_assignments.given_by` (NULL for every row before this) and `staff_team_clients.added_by`. A lead changes and takes back
-- what they gave themselves and nothing a Partner decided.
--
-- WHO GIVES WHAT is asked by the API (`domain/identity/team_rules.py`), because the tables are written by the server alone: whoever may assign clients, anything; a
-- Manager who leads the team, a client of their OWN list, no wider and no longer than they have it themselves, to their own team or to one member of it.
--
-- ROLLBACK: 1001_a_team_has_clients_and_a_manager_gives_only_their_own_rollback.sql drops the teams and with them every access they gave. Give the clients to the people one by one first, where they should keep them.

BEGIN;

CREATE TABLE IF NOT EXISTS public.staff_teams (
  id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id    UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  name       TEXT        NOT NULL CONSTRAINT staff_teams_name_check CHECK (char_length(btrim(name)) BETWEEN 2 AND 80),
  led_by    UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_by UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_staff_teams_name ON public.staff_teams (firm_id, lower(btrim(name)));
CREATE INDEX IF NOT EXISTS idx_staff_teams_led_by ON public.staff_teams (led_by) WHERE led_by IS NOT NULL;
COMMENT ON TABLE public.staff_teams IS
  'Migration 1001 (POST-B-043). A team of the practice''s own people. `led_by` is the Manager or Partner who runs it (users.id); written by the server alone.';

CREATE TABLE IF NOT EXISTS public.staff_team_members (
  id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id    UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  team_id    UUID        NOT NULL REFERENCES public.staff_teams(id) ON DELETE CASCADE,
  user_id    UUID        NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
  added_by   UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT staff_team_members_once UNIQUE (team_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_staff_team_members_user ON public.staff_team_members (user_id, firm_id);
COMMENT ON TABLE public.staff_team_members IS 'Migration 1001 (POST-B-043). Who is in a team. A member may be in more than one.';

CREATE TABLE IF NOT EXISTS public.staff_team_clients (
  id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id    UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  team_id    UUID        NOT NULL REFERENCES public.staff_teams(id) ON DELETE CASCADE,
  client_id  UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  access     TEXT        NOT NULL DEFAULT 'full' CONSTRAINT staff_team_clients_access_check CHECK (access IN ('full', 'read_only')),
  ends_on    DATE,
  added_by   UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT staff_team_clients_once UNIQUE (team_id, client_id)
);
CREATE INDEX IF NOT EXISTS idx_staff_team_clients_client ON public.staff_team_clients (client_id);
COMMENT ON TABLE public.staff_team_clients IS
  'Migration 1001 (POST-B-043). The clients a team has: to work on or only to look at, and the last day by the Indian calendar (NULL: no end), as on an assignment.';

ALTER TABLE public.user_client_assignments ADD COLUMN IF NOT EXISTS given_by UUID REFERENCES public.users(id) ON DELETE SET NULL;
COMMENT ON COLUMN public.user_client_assignments.given_by IS
  'Migration 1001 (POST-B-043). The member who gave the client (users.id); NULL where it was given before this was kept. A Manager who leads a team takes back only what they gave.';

ALTER TABLE public.staff_teams        ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.staff_team_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.staff_team_clients ENABLE ROW LEVEL SECURITY;
-- Nobody signed in reaches the three (no grant below). The rules are the second lock, the ones every client table has (084, 526, 537, 797).
DROP POLICY IF EXISTS "staff_teams_firm_isolation" ON public.staff_teams;
CREATE POLICY "staff_teams_firm_isolation" ON public.staff_teams
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "staff_team_members_firm_isolation" ON public.staff_team_members;
CREATE POLICY "staff_team_members_firm_isolation" ON public.staff_team_members
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "staff_team_clients_firm_isolation" ON public.staff_team_clients;
CREATE POLICY "staff_team_clients_firm_isolation" ON public.staff_team_clients
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "staff_team_clients_assignment_scope" ON public.staff_team_clients;
CREATE POLICY "staff_team_clients_assignment_scope" ON public.staff_team_clients
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "staff_team_clients_internal_partner_only" ON public.staff_team_clients;
CREATE POLICY "staff_team_clients_internal_partner_only" ON public.staff_team_clients
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "staff_team_clients_ro_insert" ON public.staff_team_clients;
CREATE POLICY "staff_team_clients_ro_insert" ON public.staff_team_clients
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "staff_team_clients_ro_update" ON public.staff_team_clients;
CREATE POLICY "staff_team_clients_ro_update" ON public.staff_team_clients
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "staff_team_clients_ro_delete" ON public.staff_team_clients;
CREATE POLICY "staff_team_clients_ro_delete" ON public.staff_team_clients
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.staff_teams, public.staff_team_members, public.staff_team_clients FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.staff_teams, public.staff_team_members, public.staff_team_clients TO service_role;

-- A row names a member and a client of its own firm (migrations 565 and 566).
SELECT public.guard_member_firm('public.user_client_assignments'::regclass);
SELECT public.guard_member_firm('public.staff_teams'::regclass);
SELECT public.guard_member_firm('public.staff_team_members'::regclass);
SELECT public.guard_member_firm('public.staff_team_clients'::regclass);
SELECT public.guard_client_firm('public.staff_team_clients'::regclass);

CREATE OR REPLACE FUNCTION public.guard_team_of_the_firm()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.staff_teams t WHERE t.id = NEW.team_id AND t.firm_id = NEW.firm_id) THEN
    RAISE EXCEPTION 'this team is not one of the firm''s' USING ERRCODE = '23503';
  END IF;
  RETURN NEW;
END;
$$;
COMMENT ON FUNCTION public.guard_team_of_the_firm() IS 'Migration 1001 (POST-B-043). A member and a client are put in a team of the row''s own firm.';
REVOKE ALL ON FUNCTION public.guard_team_of_the_firm() FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS row_team_in_firm ON public.staff_team_members;
CREATE TRIGGER row_team_in_firm BEFORE INSERT OR UPDATE OF team_id, firm_id ON public.staff_team_members FOR EACH ROW EXECUTE FUNCTION public.guard_team_of_the_firm();
DROP TRIGGER IF EXISTS row_team_in_firm ON public.staff_team_clients;
CREATE TRIGGER row_team_in_firm BEFORE INSERT OR UPDATE OF team_id, firm_id ON public.staff_team_clients FOR EACH ROW EXECUTE FUNCTION public.guard_team_of_the_firm();

CREATE OR REPLACE VIEW public.who_has_a_client WITH (security_invoker = true) AS
  SELECT a.firm_id, a.user_id, a.client_id, a.access, a.ends_on, false AS by_team
    FROM public.user_client_assignments a
    JOIN public.clients c ON c.id = a.client_id AND c.firm_id = a.firm_id AND NOT c.is_internal
   WHERE public.assignment_is_live(a.ends_on)
  UNION ALL
  SELECT t.firm_id, m.user_id, t.client_id,
         CASE WHEN bool_or(t.access = 'full') THEN 'full' ELSE 'read_only' END,
         -- The last day ON THESE TERMS: of the rows that let them work on it, where any does.
         CASE WHEN bool_or(t.access = 'full') THEN (CASE WHEN bool_or(t.access = 'full' AND t.ends_on IS NULL) THEN NULL ELSE max(t.ends_on) FILTER (WHERE t.access = 'full') END)
              WHEN bool_or(t.ends_on IS NULL) THEN NULL ELSE max(t.ends_on) END,
         true
    FROM public.staff_team_members m
    JOIN public.staff_team_clients t ON t.team_id = m.team_id AND t.firm_id = m.firm_id
    JOIN public.clients c ON c.id = t.client_id AND c.firm_id = t.firm_id AND NOT c.is_internal
   WHERE public.assignment_is_live(t.ends_on)
     AND NOT EXISTS (SELECT 1 FROM public.user_client_assignments o
                      WHERE o.user_id = m.user_id AND o.client_id = t.client_id AND o.firm_id = t.firm_id AND public.assignment_is_live(o.ends_on))
   GROUP BY t.firm_id, m.user_id, t.client_id;
COMMENT ON VIEW public.who_has_a_client IS
  'Migration 1001 (POST-B-043). The one answer to who has which client today: one row for each member and client, by the member''s own live assignment, and where there is none through a team. What has ended and the firm''s own practice are not in it. Every reader asks this and not the tables.';
REVOKE ALL ON public.who_has_a_client FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.who_has_a_client TO service_role;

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
        FROM public.who_has_a_client a
       WHERE a.user_id = public.get_my_user_id()
         AND a.firm_id = public.get_my_firm_id()
         AND a.client_id::text = p_client_id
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
    FROM public.who_has_a_client a
   WHERE a.user_id = (SELECT public.get_my_user_id())
     AND a.firm_id = (SELECT public.get_my_firm_id())
$$;

CREATE OR REPLACE FUNCTION public.my_read_only_client_ids()
RETURNS SETOF text
LANGUAGE sql
STABLE SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $$
  SELECT a.client_id::text
    FROM public.who_has_a_client a
   WHERE a.user_id = (SELECT public.get_my_user_id())
     AND a.firm_id = (SELECT public.get_my_firm_id())
     AND a.access = 'read_only'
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
    FROM public.who_has_a_client a
    WHERE a.firm_id = p_firm_id
      AND (p_client_ids IS NULL OR a.client_id = ANY (p_client_ids))
    GROUP BY a.user_id
  ),
  on_clients AS (
    SELECT a.user_id AS member_id,
           count(*) FILTER (WHERE c.is_filed AND c.filed_date IS NOT NULL AND c.filed_date > c.due_date) AS client_filings_late,
           count(*) FILTER (WHERE c.is_overdue)                                                         AS client_filings_overdue
    FROM public.who_has_a_client a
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
    FROM public.who_has_a_client a
    WHERE a.firm_id = p_firm_id AND a.client_id IN (SELECT client_id FROM late)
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

COMMIT;
