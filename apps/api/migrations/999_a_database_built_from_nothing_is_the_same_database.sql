-- 999_a_database_built_from_nothing_is_the_same_database.sql
--
-- WHAT IS WRONG
--     Production was made by hand before there was a runner. Ten early files here name things that did not exist when their turn came, so
--     an empty database never got what they add, and a database built from these files was not production. It was short of six tables, 42
--     columns, 23 indexes, two guards against changing what is final and the edit log's trigger on nineteen tables; 31 columns had another
--     default, type or requirement; eleven of the first row rules were still there. So a copy to rehearse a restore on could not be made from
--     the files, and a test that asked the copy was not asking production.
--
--     It was wrong the other way round too. Production has no edit-log trigger on `filings` (the record that a return was filed),
--     `government_notices` and two more, because migration 111 put it on the tables that had a firm that day and these were given theirs
--     later; the files, run in order, say it is there, and the tests believed them. Fourteen indexes the files make are not there either.
--
-- WHAT THIS DOES
--     Sections 1 to 6 bring a database built from nothing to where production is, and change nothing in production but the two empty tables of
--     section 1. Section 7 gives production what it lacks. Section 8 is for both. What the ten files do on an empty database is
--     `STOPS_FROM_ZERO` in scripts/db/apply_migrations.py.
--
-- ON PRODUCTION
--     Two tables nothing reads or writes are dropped (empty on 29-12-2026; the file refuses to run if one holds a row), four tables gain the
--     edit log's trigger, fourteen indexes are made on small tables, and the right to TRUNCATE a table, which row security does not stop, is
--     taken from the three API roles.

BEGIN;

-- 1. THE TABLES ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

-- Two that migration 068 made in production. No code has ever read or written either: a template's triggers and a step's conditions are
-- kept on the template and in the step's own settings.
DO $$
DECLARE t text; n bigint;
BEGIN
  FOREACH t IN ARRAY ARRAY['workflow_conditions', 'workflow_triggers'] LOOP
    IF to_regclass('public.' || t) IS NOT NULL THEN
      EXECUTE format('SELECT count(*) FROM public.%I', t) INTO n;
      IF n > 0 THEN
        RAISE EXCEPTION 'migration 999: % holds % rows, and nothing was meant to have written to it. Look at them before it is dropped.', t, n;
      END IF;
    END IF;
  END LOOP;
END $$;
DROP TABLE IF EXISTS public.workflow_conditions;
DROP TABLE IF EXISTS public.workflow_triggers;

CREATE TABLE IF NOT EXISTS public.assignment_rules (
  id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id             UUID        NOT NULL,
  recurring_config_id UUID        NOT NULL REFERENCES public.task_recurring_configs(id) ON DELETE CASCADE,
  rule_type           TEXT        NOT NULL CHECK (rule_type IN ('fixed_user', 'by_role', 'by_team', 'fallback')),
  target_value        TEXT,
  priority            INTEGER     NOT NULL DEFAULT 0,
  is_active           BOOLEAN     NOT NULL DEFAULT true,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.ai_memory_triggers (
  id                 UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id            UUID         NOT NULL,
  client_id          UUID,
  trigger_type       TEXT         NOT NULL,
  title              TEXT         NOT NULL,
  what_detected      TEXT         NOT NULL,
  evidence           JSONB        NOT NULL DEFAULT '[]',
  why_it_matters     TEXT         NOT NULL,
  recommended_action TEXT         NOT NULL,
  confidence         NUMERIC(5,2) NOT NULL DEFAULT 0,
  severity           TEXT         NOT NULL DEFAULT 'medium',
  status             TEXT         NOT NULL DEFAULT 'active',
  acknowledged_by    UUID,
  acknowledged_at    TIMESTAMPTZ,
  resolved_at        TIMESTAMPTZ,
  source_data        JSONB        DEFAULT '{}',
  profile_version    INTEGER,
  created_at         TIMESTAMPTZ  NOT NULL DEFAULT now(),
  updated_at         TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.pattern_anomalies (
  id              UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id         UUID          NOT NULL,
  client_id       UUID,
  anomaly_type    TEXT          NOT NULL,
  metric_name     TEXT          NOT NULL,
  baseline_value  NUMERIC(14,2),
  actual_value    NUMERIC(14,2),
  deviation_pct   NUMERIC(8,2),
  deviation_score NUMERIC(6,2),
  period          TEXT          NOT NULL,
  explanation     TEXT,
  evidence        JSONB         DEFAULT '[]',
  status          TEXT          NOT NULL DEFAULT 'open',
  created_at      TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.year_end_reports (
  id                       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id                  UUID        NOT NULL,
  client_id                UUID        NOT NULL,
  financial_year           TEXT        NOT NULL,
  prior_year_lessons       JSONB       DEFAULT '[]',
  recurring_provisions     JSONB       DEFAULT '[]',
  auditor_requests         JSONB       DEFAULT '[]',
  historical_bottlenecks   JSONB       DEFAULT '[]',
  planning_recommendations JSONB       DEFAULT '[]',
  ai_narrative             TEXT,
  generated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  status                   TEXT        NOT NULL DEFAULT 'draft'
);

ALTER TABLE public.assignment_rules   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ai_memory_triggers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.pattern_anomalies  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.year_end_reports   ENABLE ROW LEVEL SECURITY;

DO $$
DECLARE
  t    text;
  want record;
BEGIN
  FOR want IN
    SELECT * FROM (VALUES
      ('_firm_isolation',   'AS PERMISSIVE FOR ALL', 'firm_id = (SELECT public.get_my_firm_id())', true, true),
      ('_ro_insert', 'AS RESTRICTIVE FOR INSERT TO authenticated',
       'COALESCE((client_id::text IS NULL OR NOT (client_id::text IN (SELECT public.my_read_only_client_ids()))), false)', false, true),
      ('_ro_update', 'AS RESTRICTIVE FOR UPDATE TO authenticated',
       'COALESCE((client_id::text IS NULL OR NOT (client_id::text IN (SELECT public.my_read_only_client_ids()))), false)', true, true),
      ('_ro_delete', 'AS RESTRICTIVE FOR DELETE TO authenticated',
       'COALESCE((client_id::text IS NULL OR NOT (client_id::text IN (SELECT public.my_read_only_client_ids()))), false)', true, false)
    ) AS v(suffix, kind, rule, reads, writes)
  LOOP
    FOREACH t IN ARRAY ARRAY['ai_memory_triggers', 'pattern_anomalies', 'year_end_reports'] LOOP
      IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = t AND policyname = t || want.suffix) THEN
        EXECUTE format('CREATE POLICY %I ON public.%I %s', t || want.suffix, t, want.kind)
          || CASE WHEN want.reads THEN format(' USING (%s)', want.rule) ELSE '' END
          || CASE WHEN want.writes THEN format(' WITH CHECK (%s)', want.rule) ELSE '' END;
      END IF;
    END LOOP;
  END LOOP;
  -- Only the clients assigned to the person asking (migration 526's form), written out so that whoever reads this file for the rule finds it.
  FOREACH t IN ARRAY ARRAY['ai_memory_triggers', 'pattern_anomalies', 'year_end_reports'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = t AND policyname = t || '_assignment_scope') THEN
      EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
        'USING (COALESCE((client_id::text IS NULL OR (SELECT public.get_my_role()) = ''Partner'' OR client_id::text IN (SELECT public.my_assigned_client_ids())), false)) '
        'WITH CHECK (COALESCE((client_id::text IS NULL OR (SELECT public.get_my_role()) = ''Partner'' OR client_id::text IN (SELECT public.my_assigned_client_ids())), false))',
        t || '_assignment_scope', t);
    END IF;
  END LOOP;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'assignment_rules' AND policyname = 'assignment_rules_own_firm') THEN
    CREATE POLICY assignment_rules_own_firm ON public.assignment_rules FOR ALL USING (firm_id = (SELECT public.get_my_firm_id()));
  END IF;
  -- A row that names a client names one of its own firm (migration 565's installer).
  FOREACH t IN ARRAY ARRAY['ai_memory_triggers', 'pattern_anomalies', 'year_end_reports'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = ('public.' || t)::regclass AND tgname = 'row_client_in_firm_ins') THEN
      PERFORM public.guard_client_firm(('public.' || t)::regclass);
    END IF;
  END LOOP;
END $$;

GRANT SELECT ON public.assignment_rules, public.ai_memory_triggers, public.pattern_anomalies, public.year_end_reports TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.assignment_rules, public.ai_memory_triggers, public.pattern_anomalies, public.year_end_reports TO service_role;

-- 2. THE COLUMNS ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

ALTER TABLE public.brought_forward_losses
  ADD COLUMN IF NOT EXISTS is_expired BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE public.client_timeline_events
  ADD COLUMN IF NOT EXISTS created_by TEXT,
  ADD COLUMN IF NOT EXISTS metadata   JSONB,
  ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE public.einvoice_records
  ADD COLUMN IF NOT EXISTS signed_invoice TEXT;
ALTER TABLE public.financial_statement_versions
  ADD COLUMN IF NOT EXISTS statements_data JSONB NOT NULL DEFAULT '{}';
ALTER TABLE public.firm_profiles
  ADD COLUMN IF NOT EXISTS avg_revenue_per_client_paise BIGINT DEFAULT 0,
  ADD COLUMN IF NOT EXISTS avg_tasks_per_client         NUMERIC(6,2),
  ADD COLUMN IF NOT EXISTS billing_recovery_rate        NUMERIC(5,2) DEFAULT 85,
  ADD COLUMN IF NOT EXISTS capacity_risk_months         JSONB DEFAULT '[]',
  ADD COLUMN IF NOT EXISTS common_bottleneck_types      JSONB DEFAULT '[]',
  ADD COLUMN IF NOT EXISTS common_risk_categories       JSONB DEFAULT '[]',
  ADD COLUMN IF NOT EXISTS deadline_concentration       JSONB DEFAULT '{}',
  ADD COLUMN IF NOT EXISTS is_current                   BOOLEAN NOT NULL DEFAULT true,
  ADD COLUMN IF NOT EXISTS last_computed_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  ADD COLUMN IF NOT EXISTS peak_workload_months         JSONB DEFAULT '[]',
  ADD COLUMN IF NOT EXISTS portfolio_compliance_score   NUMERIC(5,2) DEFAULT 75,
  ADD COLUMN IF NOT EXISTS portfolio_health_trend       TEXT DEFAULT 'stable',
  ADD COLUMN IF NOT EXISTS revenue_growth_trend         TEXT DEFAULT 'stable',
  ADD COLUMN IF NOT EXISTS team_utilisation_trend       TEXT DEFAULT 'stable';
ALTER TABLE public.form_26as_reconciliations
  ADD COLUMN IF NOT EXISTS health_penalty_applied BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS updated_at             TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE public.form_26as_records
  ADD COLUMN IF NOT EXISTS deductor_pan TEXT;
ALTER TABLE public.itr_filings
  ADD COLUMN IF NOT EXISTS itr_v_date     DATE,
  ADD COLUMN IF NOT EXISTS itr_v_received BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE public.pending_invites
  ADD COLUMN IF NOT EXISTS accepted_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS expires_at  TIMESTAMPTZ NOT NULL DEFAULT (now() + INTERVAL '7 days');
ALTER TABLE public.tally_migration_items
  ADD COLUMN IF NOT EXISTS mapped_data JSONB;
ALTER TABLE public.tally_migration_jobs
  ADD COLUMN IF NOT EXISTS error_message     TEXT,
  ADD COLUMN IF NOT EXISTS rollback_data     JSONB,
  ADD COLUMN IF NOT EXISTS started_at        TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS validation_errors JSONB NOT NULL DEFAULT '[]';
ALTER TABLE public.tax_computation_snapshots
  ADD COLUMN IF NOT EXISTS brought_forward_losses_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS capital_gains_ltcg_paise     BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS capital_gains_stcg_paise     BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS house_property_income_paise  BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS total_deductions_paise       BIGINT NOT NULL DEFAULT 0;
ALTER TABLE public.tax_deduction_claims
  ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE public.tax_disallowances
  ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE public.xbrl_packages
  ADD COLUMN IF NOT EXISTS notes   TEXT,
  ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1;

-- What a column must hold and starts with, as production has it. Only a column that differs is altered, so in production none is.
DO $$
DECLARE
  want record;
  has  record;
BEGIN
  FOR want IN
    SELECT * FROM (VALUES
      ('account_group_mappings',       'normal_balance',     true,  $d$'debit'::text$d$),
      ('client_timeline_events',       'actor_type',         false, NULL),
      ('client_timeline_events',       'event_type',         false, NULL),
      ('client_timeline_events',       'financial_year',     false, NULL),
      ('client_timeline_events',       'severity',           true,  $d$'info'::text$d$),
      ('client_timeline_events',       'visibility',         true,  $d$'all'::text$d$),
      ('einvoice_records',             'provider_response',  true,  $d$'{}'::jsonb$d$),
      ('escalation_rules',             'id',                 true,  $d$gen_random_uuid()$d$),
      ('eway_bill_records',            'provider_response',  true,  $d$'{}'::jsonb$d$),
      ('financial_statement_versions', 'trial_balance_hash', false, NULL),
      ('firm_profiles',                'created_at',         true,  $d$now()$d$),
      ('firm_profiles',                'updated_at',         true,  $d$now()$d$),
      ('form_26as_uploads',            'status',             false, NULL),
      ('gst_portal_snapshots',         'data',               true,  $d$'{}'::jsonb$d$),
      ('gst_portal_snapshots',         'provider',           true,  $d$'manual'::text$d$),
      ('gst_portal_snapshots',         'synced_at',          true,  $d$now()$d$),
      ('gst_sync_jobs',                'scope',              true,  $d$'[]'::jsonb$d$),
      ('tally_migration_items',        'tally_data',         true,  $d$'{}'::jsonb$d$),
      ('tally_migration_items',        'validation_errors',  true,  $d$'[]'::jsonb$d$),
      ('tally_migration_jobs',         'import_audit_log',   true,  $d$'[]'::jsonb$d$),
      ('tally_migration_jobs',         'import_types',       true,  $d$'[]'::jsonb$d$),
      ('task_escalations',             'id',                 true,  $d$gen_random_uuid()$d$),
      ('tax_computation_snapshots',    'computation_json',   true,  $d$'{}'::jsonb$d$),
      ('workflow_steps',               'id',                 true,  $d$gen_random_uuid()$d$),
      ('xbrl_packages',                'balance_sheet_json', true,  $d$'{}'::jsonb$d$),
      ('xbrl_packages',                'missing_tags',       true,  $d$'[]'::jsonb$d$),
      ('xbrl_packages',                'notes_json',         true,  $d$'{}'::jsonb$d$),
      ('xbrl_packages',                'pnl_json',           true,  $d$'{}'::jsonb$d$),
      ('xbrl_packages',                'validation_errors',  true,  $d$'[]'::jsonb$d$),
      ('year_end_exports',             'storage_path',       true,  $d$''::text$d$)
    ) AS v(tab, col, required, starts_as)
  LOOP
    SELECT a.attnotnull AS required, pg_get_expr(d.adbin, d.adrelid) AS starts_as INTO STRICT has
      FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
     WHERE a.attrelid = ('public.' || want.tab)::regclass AND a.attname = want.col AND NOT a.attisdropped;
    IF has.starts_as IS DISTINCT FROM want.starts_as THEN
      EXECUTE format('ALTER TABLE public.%I ALTER COLUMN %I ', want.tab, want.col) || COALESCE('SET DEFAULT ' || want.starts_as, 'DROP DEFAULT');
    END IF;
    IF want.required AND NOT has.required THEN
      EXECUTE format('UPDATE public.%I SET %I = %s WHERE %I IS NULL', want.tab, want.col, want.starts_as, want.col);
      EXECUTE format('ALTER TABLE public.%I ALTER COLUMN %I SET NOT NULL', want.tab, want.col);
    ELSIF has.required AND NOT want.required THEN
      EXECUTE format('ALTER TABLE public.%I ALTER COLUMN %I DROP NOT NULL', want.tab, want.col);
    END IF;
  END LOOP;
  IF (SELECT format_type(atttypid, atttypmod) FROM pg_attribute
       WHERE attrelid = 'public.workflow_steps'::regclass AND attname = 'estimated_hours') <> 'numeric' THEN
    ALTER TABLE public.workflow_steps ALTER COLUMN estimated_hours TYPE NUMERIC;
  END IF;
END $$;

-- Six lists of allowed words that no column uses.
DROP TYPE IF EXISTS public.entity_kind, public.event_actor_type, public.event_category, public.event_severity, public.event_visibility,
  public.relationship_kind;

-- 3. THE INDEXES PRODUCTION HAS, and not the ones it does without: each dropped here starts with a column another index of the table
--    already starts with, or with one no screen looks a row up by ─────────────────────────────────────────────────────────────────────

CREATE INDEX IF NOT EXISTS idx_amt_client  ON public.ai_memory_triggers (client_id, trigger_type);
CREATE INDEX IF NOT EXISTS idx_amt_created ON public.ai_memory_triggers (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_amt_firm    ON public.ai_memory_triggers (firm_id, status);
CREATE INDEX IF NOT EXISTS idx_amt_type    ON public.ai_memory_triggers (firm_id, trigger_type, status);
CREATE INDEX IF NOT EXISTS idx_assignment_rules_firm_id             ON public.assignment_rules (firm_id);
CREATE INDEX IF NOT EXISTS idx_assignment_rules_recurring_config_id ON public.assignment_rules (recurring_config_id);
CREATE INDEX IF NOT EXISTS idx_pa_client ON public.pattern_anomalies (client_id);
CREATE INDEX IF NOT EXISTS idx_pa_firm   ON public.pattern_anomalies (firm_id, status);
CREATE INDEX IF NOT EXISTS idx_yer_client ON public.year_end_reports (client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_yer_firm   ON public.year_end_reports (firm_id);
CREATE INDEX IF NOT EXISTS idx_ai_messages_conv_order   ON public.ai_messages (conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ai_recs_pending_priority ON public.ai_recommendations (firm_id, priority, created_at DESC) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_bf_losses_client         ON public.brought_forward_losses (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_cph_client               ON public.client_profile_history (firm_id, client_id, computed_at DESC);
CREATE INDEX IF NOT EXISTS idx_cp_computed              ON public.client_profiles (last_computed_at);
CREATE INDEX IF NOT EXISTS idx_cp_current               ON public.client_profiles (firm_id, is_current) WHERE is_current = true;
CREATE INDEX IF NOT EXISTS idx_client_timeline_events_created_at  ON public.client_timeline_events (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_client_timeline_events_firm_client ON public.client_timeline_events (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_26as_uploads_client_fy   ON public.form_26as_uploads (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_itr_versions_filing      ON public.itr_filing_versions (itr_filing_id);
CREATE INDEX IF NOT EXISTS idx_tally_items_job          ON public.tally_migration_items (job_id);
CREATE INDEX IF NOT EXISTS idx_tax_snapshots_client_fy  ON public.tax_computation_snapshots (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_wf_approvals_due         ON public.workflow_approvals (firm_id, due_at) WHERE status = 'pending';

DROP INDEX IF EXISTS
  public.idx_agm_firm_id, public.idx_agm_schedule_line, public.idx_agm_statement_type,
  public.idx_bank_statements_firm_id,
  public.idx_bank_transactions_firm_id, public.idx_bank_txns_firm_client, public.idx_bank_txns_match_status, public.idx_bank_txns_transaction_date,
  public.client_profiles_client_id_idx, public.client_profiles_firm_id_idx, public.client_profiles_tags_idx,
  public.idx_timeline_client_category, public.idx_timeline_client_fy,
  public.idx_clients_archived, public.idx_clients_is_test,
  public.idx_escalation_rules_active,
  public.idx_fsv_engagement_id,
  public.idx_journal_entries_client_id,
  public.idx_notifications_created_at,
  public.idx_task_escalations_escalated_at,
  public.idx_tasks_assigned_to, public.idx_tasks_firm_status,
  public.idx_team_members_firm_id,
  public.idx_workflow_steps_workflow,
  public.idx_yea_status,
  public.idx_yee_firm_id, public.idx_yee_fy, public.idx_yee_status;

-- Two that have one name and two shapes.
DO $$
BEGIN
  IF pg_get_indexdef('public.idx_filings_client_id'::regclass) LIKE '%WHERE%' THEN
    DROP INDEX public.idx_filings_client_id;
    CREATE INDEX idx_filings_client_id ON public.filings (client_id);
  END IF;
  IF pg_get_indexdef('public.idx_pending_invites_firm'::regclass) LIKE '%email%' THEN
    DROP INDEX public.idx_pending_invites_firm;
    CREATE INDEX idx_pending_invites_firm ON public.pending_invites (firm_id);
  END IF;
END $$;

-- 4. THE FUNCTIONS AND TRIGGERS ───────────────────────────────────────────────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION public.prevent_snapshot_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_catalog
AS $$
BEGIN
  IF OLD.computation_json IS DISTINCT FROM NEW.computation_json
     OR OLD.regime IS DISTINCT FROM NEW.regime
     OR OLD.taxable_income_paise IS DISTINCT FROM NEW.taxable_income_paise
     OR OLD.tax_liability_paise IS DISTINCT FROM NEW.tax_liability_paise THEN
    RAISE EXCEPTION 'Tax computation snapshots are immutable — create a new version instead';
  END IF;
  RETURN NEW;
END;
$$;
CREATE OR REPLACE FUNCTION public.prevent_itr_version_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_catalog
AS $$
BEGIN
  RAISE EXCEPTION 'ITR filing versions are immutable records';
END;
$$;
REVOKE EXECUTE ON FUNCTION public.prevent_snapshot_mutation(), public.prevent_itr_version_mutation() FROM PUBLIC, anon, authenticated, service_role;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'public.tax_computation_snapshots'::regclass AND tgname = 'trg_prevent_snapshot_mutation') THEN
    CREATE TRIGGER trg_prevent_snapshot_mutation BEFORE UPDATE ON public.tax_computation_snapshots
      FOR EACH ROW EXECUTE FUNCTION public.prevent_snapshot_mutation();
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'public.itr_filing_versions'::regclass AND tgname = 'trg_prevent_itr_version_update') THEN
    CREATE TRIGGER trg_prevent_itr_version_update BEFORE UPDATE OR DELETE ON public.itr_filing_versions
      FOR EACH ROW EXECUTE FUNCTION public.prevent_itr_version_mutation();
  END IF;
END $$;

-- A posted entry is guarded by trg_journal_immutability and trg_journal_immutability_delete; this was migration 055's earlier one.
DROP TRIGGER IF EXISTS trg_prevent_posted_journal_update ON public.journal_entries;
DROP TRIGGER IF EXISTS client_profiles_updated_at ON public.client_profiles;
DROP TRIGGER IF EXISTS firm_profiles_updated_at ON public.firm_profiles;

ALTER FUNCTION public.set_updated_at()                 SECURITY INVOKER;
ALTER FUNCTION public.audit_log_block_mutation()       SET search_path = public, pg_catalog;
ALTER FUNCTION public.health_grade_from_score(integer) SET search_path = public, pg_catalog;
ALTER FUNCTION public.update_updated_at()              SET search_path = public, pg_catalog;
ALTER FUNCTION public.update_updated_at_column()       SET search_path = public, pg_catalog;
REVOKE EXECUTE ON FUNCTION public.get_my_firm_id(), public.is_fy_locked(uuid, date) FROM PUBLIC;

-- 5. ELEVEN ROW RULES OF THE FIRST FILES, each beside a later one that says the same or less ─────────────────────────────────────────

DROP POLICY IF EXISTS automation_executions_own_firm ON public.automation_executions;
DROP POLICY IF EXISTS firm_isolation                 ON public.client_timeline_events;
DROP POLICY IF EXISTS filings_own_firm               ON public.filings;
DROP POLICY IF EXISTS fixed_assets_own_firm          ON public.fixed_assets;
DROP POLICY IF EXISTS firm_isolation                 ON public.form_26as_uploads;
DROP POLICY IF EXISTS permission_grants_own_firm     ON public.permission_grants;
DROP POLICY IF EXISTS task_escalations_own_firm      ON public.task_escalations;
DROP POLICY IF EXISTS team_members_own_firm          ON public.team_members;
DROP POLICY IF EXISTS firm_isolation                 ON public.workflow_steps;
DROP POLICY IF EXISTS workflow_steps_own_firm        ON public.workflow_steps;
DROP POLICY IF EXISTS workflows_own_firm             ON public.workflows;

-- 6. TWO THINGS OUTSIDE THE TABLES ────────────────────────────────────────────────────────────────────────────────────────────────────

-- The place a firm's logo is kept. It was made in the dashboard, with a limit of 5 MB and pictures only.
INSERT INTO storage.buckets (id, name, public) VALUES ('firm-assets', 'firm-assets', true) ON CONFLICT (id) DO NOTHING;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'storage' AND table_name = 'buckets' AND column_name = 'allowed_mime_types') THEN
    EXECUTE $q$UPDATE storage.buckets SET file_size_limit = 5242880,
                      allowed_mime_types = ARRAY['image/png', 'image/jpeg', 'image/jpg', 'image/svg+xml', 'image/webp']
                WHERE id = 'firm-assets' AND file_size_limit IS NULL AND allowed_mime_types IS NULL$q$;
  END IF;
END $$;

-- The runner's own two tables. It makes them before the first file runs, so they start with whatever the project gives a new table.
ALTER TABLE public.schema_migrations         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.schema_migration_failures ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.schema_migrations, public.schema_migration_failures FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.schema_migrations, public.schema_migration_failures TO service_role;

-- 7. WHAT PRODUCTION LACKED ───────────────────────────────────────────────────────────────────────────────────────────────────────────

-- Who a client's recurring task goes to is as visible as the recurring task. The table asked the firm alone, so a member not assigned to the client could read it under their own
-- sign-in; it holds no row. The rule is that of migrations 527 to 529 for a table that hangs from a client's row, and those files could not see this one: no database built from
-- them had it.
DROP POLICY IF EXISTS assignment_rules_parent_visible ON public.assignment_rules;
CREATE POLICY assignment_rules_parent_visible ON public.assignment_rules AS RESTRICTIVE FOR ALL
  USING (EXISTS (SELECT 1 FROM public.task_recurring_configs p WHERE p.id = assignment_rules.recurring_config_id))
  WITH CHECK (EXISTS (SELECT 1 FROM public.task_recurring_configs p WHERE p.id = assignment_rules.recurring_config_id));

-- What the AI noticed about a client, what it found out of pattern and its drafts of a year end: read, under a member's own sign-in, only with a permission some route that reads
-- them asks for (migration 958's rule, which could not see these three either). A Reviewer assigned to the client could, and no screen of theirs shows any of it.
DROP POLICY IF EXISTS ai_memory_triggers_read_tier ON public.ai_memory_triggers;
CREATE POLICY ai_memory_triggers_read_tier ON public.ai_memory_triggers AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS pattern_anomalies_read_tier ON public.pattern_anomalies;
CREATE POLICY pattern_anomalies_read_tier ON public.pattern_anomalies AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS year_end_reports_read_tier ON public.year_end_reports;
CREATE POLICY year_end_reports_read_tier ON public.year_end_reports AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));

-- The edit log's trigger. In production it was missing on the first four; on a database built from nothing, on the rest.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'automation_executions', 'filings', 'government_notices', 'permission_grants',
    'assignment_rules', 'brought_forward_losses', 'einvoice_records', 'eway_bill_records', 'form_26as_reconciliations', 'form_26as_records',
    'itr_filing_versions', 'itr_filings', 'pending_invites', 'tax_computation_snapshots', 'tax_deduction_claims', 'tax_disallowances',
    'workflow_approvals', 'workflow_instances', 'workflow_schedules', 'xbrl_packages', 'year_end_checklist_items', 'year_end_notes', 'year_end_reports'
  ] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = ('public.' || t)::regclass AND tgname = 'trg_audit_capture') THEN
      EXECUTE format('CREATE TRIGGER trg_audit_capture AFTER INSERT OR DELETE OR UPDATE ON public.%I FOR EACH ROW EXECUTE FUNCTION public.audit_capture()', t);
    END IF;
  END LOOP;
END $$;
-- Not on this one: a row IS an uploaded GSTR-2B file, whole, with who sent it and when. A copy of the file in the edit log for each change
-- to it would be a second store of it. Production never had the trigger here.
DROP TRIGGER IF EXISTS trg_audit_capture ON public.gstr2b_uploads;

-- Lists read newest first (migration 113, for the work page), and columns a lookup or a delete starts from with no index to start with.
CREATE INDEX IF NOT EXISTS idx_tasks_firm_created          ON public.tasks (firm_id, created_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_tasks_firm_updated          ON public.tasks (firm_id, updated_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_time_entries_firm_started   ON public.time_entries (firm_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_timeline_client_date        ON public.client_timeline_events (client_id, created_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_notifications_user_id       ON public.notifications (user_id);
CREATE INDEX IF NOT EXISTS idx_filings_firm_id             ON public.filings (firm_id) WHERE firm_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_government_notices_firm_client_status ON public.government_notices (firm_id, client_id, status);
CREATE INDEX IF NOT EXISTS idx_fsv_firm_id                 ON public.financial_statement_versions (firm_id);
CREATE INDEX IF NOT EXISTS idx_yea_engagement_id           ON public.year_end_adjustments (engagement_id);
CREATE INDEX IF NOT EXISTS idx_yea_client_id               ON public.year_end_adjustments (client_id);
CREATE INDEX IF NOT EXISTS idx_yea_firm_id                 ON public.year_end_adjustments (firm_id);
CREATE INDEX IF NOT EXISTS idx_yee_client_id               ON public.year_end_engagements (client_id);
CREATE INDEX IF NOT EXISTS idx_yex_engagement_id           ON public.year_end_exports (engagement_id);
CREATE INDEX IF NOT EXISTS idx_yex_firm_id                 ON public.year_end_exports (firm_id);

-- 8. WHAT THE THREE API ROLES HOLD ────────────────────────────────────────────────────────────────────────────────────────────────────

-- TRUNCATE empties a table and row security is not asked. No request of the API can send one; nothing needs the right, so nobody has it.
REVOKE TRUNCATE, REFERENCES, TRIGGER ON ALL TABLES IN SCHEMA public FROM anon, authenticated, service_role;

-- And what the next table, sequence or function starts with: nothing for a visitor or a signed-in person, the four plain rights for the server.
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE TRUNCATE, REFERENCES, TRIGGER ON TABLES FROM service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM anon, authenticated, service_role;

-- PostgreSQL 17 (production) has one more table right, MAINTAIN.
DO $$
BEGIN
  IF current_setting('server_version_num')::int >= 170000 THEN
    EXECUTE 'REVOKE MAINTAIN ON ALL TABLES IN SCHEMA public FROM anon, authenticated, service_role';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE MAINTAIN ON TABLES FROM service_role';
  END IF;
END $$;

COMMIT;
