-- 1012_no_role_reads_a_table_whose_route_is_gone.sql
-- Ledger POST-A-162 (31-12-2026).
--
-- WHAT WAS WRONG. Some two hundred routes no screen asked are deleted with this change. Eight tables were read for a person by those routes and by
-- nothing else, and six more were read for an Executive only by the one that started the nightly run by hand. The signed-in role could still read all
-- fourteen with a hand-made request. Migration 958 took such reads away, and its test holds the rule for what a later change leaves.
--
-- WHAT THIS DOES.
--   1. SELECT is taken from the signed-in role, the anonymous role and PUBLIC on the eight. The server's role keeps it: the export of a firm's
--      records still carries them.
--   2. The read policy of the six no longer names the permission of the deleted route. Each still names every permission a route that reads the table
--      asks, which `tests/test_a_role_reads_only_what_a_route_of_theirs_reads_pg.py` holds from both sides.
--
-- Idempotent. Reversible: the rollback gives the reads back. No row is touched.

SELECT set_config('lock_timeout', '15s', true);

-- ── 1. nothing reads these for a person ──────────────────────────────────────
REVOKE SELECT ON public.account_group_mappings FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.assignment_rules FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.automation_executions FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.automation_rules FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.gst_portal_snapshots FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.gst_sync_jobs FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.itr_filing_versions FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.reminder_settings FROM PUBLIC, authenticated, anon;

-- ── 2. an Executive has no route that reads these ────────────────────────────
DROP POLICY IF EXISTS ai_memory_triggers_read_tier ON public.ai_memory_triggers;
CREATE POLICY ai_memory_triggers_read_tier ON public.ai_memory_triggers AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS client_period_metrics_read_tier ON public.client_period_metrics;
CREATE POLICY client_period_metrics_read_tier ON public.client_period_metrics AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('analytics', 'read', 'Manager'))
      OR (SELECT public.my_permission('team', 'read', 'Manager'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS firm_profiles_read_tier ON public.firm_profiles;
CREATE POLICY firm_profiles_read_tier ON public.firm_profiles AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS pattern_anomalies_read_tier ON public.pattern_anomalies;
CREATE POLICY pattern_anomalies_read_tier ON public.pattern_anomalies AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS scheduler_runs_read_tier ON public.scheduler_runs;
CREATE POLICY scheduler_runs_read_tier ON public.scheduler_runs AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('team', 'read', 'Manager'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS year_end_reports_read_tier ON public.year_end_reports;
CREATE POLICY year_end_reports_read_tier ON public.year_end_reports AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
