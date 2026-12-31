-- Rollback of 1012: the read of the eight tables is given back to the signed-in role, and the six policies name `task:write` again.

GRANT SELECT ON public.account_group_mappings TO authenticated;
GRANT SELECT ON public.assignment_rules TO authenticated;
GRANT SELECT ON public.automation_executions TO authenticated;
GRANT SELECT ON public.automation_rules TO authenticated;
GRANT SELECT ON public.gst_portal_snapshots TO authenticated;
GRANT SELECT ON public.gst_sync_jobs TO authenticated;
GRANT SELECT ON public.itr_filing_versions TO authenticated;
GRANT SELECT ON public.reminder_settings TO authenticated;

DROP POLICY IF EXISTS ai_memory_triggers_read_tier ON public.ai_memory_triggers;
CREATE POLICY ai_memory_triggers_read_tier ON public.ai_memory_triggers AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS client_period_metrics_read_tier ON public.client_period_metrics;
CREATE POLICY client_period_metrics_read_tier ON public.client_period_metrics AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('analytics', 'read', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'read', 'Manager'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS firm_profiles_read_tier ON public.firm_profiles;
CREATE POLICY firm_profiles_read_tier ON public.firm_profiles AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS pattern_anomalies_read_tier ON public.pattern_anomalies;
CREATE POLICY pattern_anomalies_read_tier ON public.pattern_anomalies AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS scheduler_runs_read_tier ON public.scheduler_runs;
CREATE POLICY scheduler_runs_read_tier ON public.scheduler_runs AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'read', 'Manager'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

DROP POLICY IF EXISTS year_end_reports_read_tier ON public.year_end_reports;
CREATE POLICY year_end_reports_read_tier ON public.year_end_reports AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
