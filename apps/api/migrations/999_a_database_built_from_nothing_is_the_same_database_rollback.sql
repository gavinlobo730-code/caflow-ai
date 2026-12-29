-- Rollback for 999. It takes back what 999 gave production (section 7) and puts the two empty tables back. It does not take back:
--   * sections 1 to 6, which in production were already so: a rollback must never drop a table or a column that was there before;
--   * the right to TRUNCATE, which nothing used, and the default privileges.
-- On a database built from nothing this leaves it as production was on 29-12-2026.

BEGIN;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['automation_executions', 'filings', 'government_notices', 'permission_grants'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS trg_audit_capture ON public.%I', t);
  END LOOP;
END $$;

DROP POLICY IF EXISTS assignment_rules_parent_visible ON public.assignment_rules;
DROP POLICY IF EXISTS ai_memory_triggers_read_tier ON public.ai_memory_triggers;
DROP POLICY IF EXISTS pattern_anomalies_read_tier ON public.pattern_anomalies;
DROP POLICY IF EXISTS year_end_reports_read_tier ON public.year_end_reports;

DROP INDEX IF EXISTS
  public.idx_tasks_firm_created, public.idx_tasks_firm_updated, public.idx_time_entries_firm_started, public.idx_timeline_client_date,
  public.idx_notifications_user_id, public.idx_filings_firm_id, public.idx_government_notices_firm_client_status, public.idx_fsv_firm_id,
  public.idx_yea_engagement_id, public.idx_yea_client_id, public.idx_yea_firm_id, public.idx_yee_client_id, public.idx_yex_engagement_id,
  public.idx_yex_firm_id;

CREATE TABLE IF NOT EXISTS public.workflow_triggers (
  id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  template_id    UUID        NOT NULL REFERENCES public.workflow_templates(id) ON DELETE CASCADE,
  trigger_type   TEXT        NOT NULL,
  trigger_config JSONB       NOT NULL DEFAULT '{}',
  is_active      BOOLEAN     NOT NULL DEFAULT true,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_wf_triggers_template ON public.workflow_triggers (template_id);
CREATE INDEX IF NOT EXISTS idx_wf_triggers_type     ON public.workflow_triggers (trigger_type, is_active);
CREATE TABLE IF NOT EXISTS public.workflow_conditions (
  id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  step_id         UUID        NOT NULL REFERENCES public.workflow_steps(id) ON DELETE CASCADE,
  condition_group TEXT        NOT NULL DEFAULT 'AND',
  field           TEXT        NOT NULL,
  operator        TEXT        NOT NULL,
  value           TEXT        NOT NULL,
  value_type      TEXT        NOT NULL DEFAULT 'string',
  parent_id       UUID,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_wf_conditions_step ON public.workflow_conditions (step_id);
ALTER TABLE public.workflow_triggers   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workflow_conditions ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON public.workflow_triggers, public.workflow_conditions TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.workflow_triggers, public.workflow_conditions TO service_role;

COMMIT;
