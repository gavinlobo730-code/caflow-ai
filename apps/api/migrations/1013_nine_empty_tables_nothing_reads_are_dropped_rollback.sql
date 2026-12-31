-- Rollback of migration 1013: the nine tables come back EMPTY in the shape every migration up to 1012 left them in, with their keys, rules, indexes and
-- triggers, read by nobody signed in, and accounts_named_elsewhere asks account_group_mappings again (migration 995's body). Nothing in the API reads or
-- writes any of them.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DROP TABLE IF EXISTS public.task_escalations;
DROP TABLE IF EXISTS public.escalation_rules;
DROP TABLE IF EXISTS public.assignment_rules;
DROP TABLE IF EXISTS public.automation_executions;
DROP TABLE IF EXISTS public.automation_rules;
DROP TABLE IF EXISTS public.account_group_mappings;
DROP TABLE IF EXISTS public.gst_portal_snapshots;
DROP TABLE IF EXISTS public.gst_sync_jobs;
DROP TABLE IF EXISTS public.reminder_settings;

CREATE TABLE public.account_group_mappings (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    firm_id uuid NOT NULL,
    account_id uuid NOT NULL,
    account_name text,
    statement_type text,
    schedule_line text NOT NULL,
    sub_line text,
    sequence_no integer DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    normal_balance text DEFAULT 'debit'::text NOT NULL,
    account_type text,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT account_group_mappings_normal_balance_check CHECK ((normal_balance = ANY (ARRAY['debit'::text, 'credit'::text]))),
    CONSTRAINT account_group_mappings_statement_type_check CHECK ((statement_type = ANY (ARRAY['balance_sheet'::text, 'profit_loss'::text])))
);
CREATE TABLE public.assignment_rules (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    firm_id uuid NOT NULL,
    recurring_config_id uuid NOT NULL,
    rule_type text NOT NULL,
    target_value text,
    priority integer DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT assignment_rules_rule_type_check CHECK ((rule_type = ANY (ARRAY['fixed_user'::text, 'by_role'::text, 'by_team'::text, 'fallback'::text])))
);
CREATE TABLE public.automation_executions (
    id uuid DEFAULT public.uuid_generate_v4() NOT NULL,
    rule_id uuid NOT NULL,
    trigger_data jsonb,
    status text NOT NULL,
    result_data jsonb,
    error_message text,
    executed_at timestamp with time zone DEFAULT now() NOT NULL,
    firm_id uuid,
    CONSTRAINT automation_executions_status_check CHECK ((status = ANY (ARRAY['success'::text, 'failed'::text, 'skipped'::text])))
);
CREATE TABLE public.automation_rules (
    id uuid DEFAULT public.uuid_generate_v4() NOT NULL,
    firm_id uuid,
    name text NOT NULL,
    trigger_type text NOT NULL,
    trigger_config jsonb DEFAULT '{}'::jsonb NOT NULL,
    action_type text NOT NULL,
    action_config jsonb DEFAULT '{}'::jsonb NOT NULL,
    is_enabled boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT automation_rules_action_type_check CHECK ((action_type = ANY (ARRAY['create_task'::text, 'send_notification'::text, 'update_status'::text, 'assign_user'::text, 'create_insight'::text]))),
    CONSTRAINT automation_rules_trigger_type_check CHECK ((trigger_type = ANY (ARRAY['risk_detected'::text, 'document_uploaded'::text, 'compliance_due'::text, 'status_changed'::text, 'deadline_approaching'::text])))
);
CREATE TABLE public.escalation_rules (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    firm_id uuid NOT NULL,
    rule_type text NOT NULL,
    days_threshold integer NOT NULL,
    escalate_to_role text,
    reassign_to_role text,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT escalation_rules_rule_type_check CHECK ((rule_type = ANY (ARRAY['due_soon'::text, 'overdue'::text, 'reassign_overdue'::text, 'manager_notify'::text])))
);
CREATE TABLE public.gst_portal_snapshots (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    firm_id uuid NOT NULL,
    client_id uuid NOT NULL,
    gstin text NOT NULL,
    snapshot_type text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    sync_job_id uuid,
    synced_at timestamp with time zone DEFAULT now() NOT NULL,
    financial_year text,
    period text,
    provider text DEFAULT 'manual'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT gst_portal_snapshots_snapshot_type_check CHECK ((snapshot_type = ANY (ARRAY['profile'::text, 'filing_status'::text, 'return_history'::text, 'liability_summary'::text, 'gstr1_status'::text, 'gstr3b_status'::text])))
);
CREATE TABLE public.gst_sync_jobs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    firm_id uuid NOT NULL,
    client_id uuid NOT NULL,
    gstin text NOT NULL,
    sync_type text DEFAULT 'manual'::text NOT NULL,
    scope jsonb DEFAULT '[]'::jsonb NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    triggered_by uuid NOT NULL,
    snapshots_created integer DEFAULT 0 NOT NULL,
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    error_message text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT gst_sync_jobs_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'running'::text, 'completed'::text, 'partial_failure'::text, 'error'::text]))),
    CONSTRAINT gst_sync_jobs_sync_type_check CHECK ((sync_type = ANY (ARRAY['manual'::text, 'scheduled'::text])))
);
CREATE TABLE public.reminder_settings (
    firm_id uuid NOT NULL,
    enabled boolean DEFAULT true NOT NULL,
    interval_days integer DEFAULT 7 NOT NULL,
    max_reminders integer DEFAULT 3 NOT NULL,
    attach_pdf boolean DEFAULT true NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE public.task_escalations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    task_id uuid NOT NULL,
    escalation_rule_id uuid NOT NULL,
    escalated_at timestamp with time zone DEFAULT now() NOT NULL,
    escalation_type text NOT NULL,
    CONSTRAINT task_escalations_escalation_type_check CHECK ((escalation_type = ANY (ARRAY['due_soon'::text, 'overdue'::text, 'reassigned'::text])))
);
ALTER TABLE ONLY public.account_group_mappings
    ADD CONSTRAINT account_group_mappings_firm_id_account_id_key UNIQUE (firm_id, account_id);
ALTER TABLE ONLY public.account_group_mappings
    ADD CONSTRAINT account_group_mappings_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.assignment_rules
    ADD CONSTRAINT assignment_rules_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.automation_executions
    ADD CONSTRAINT automation_executions_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.automation_rules
    ADD CONSTRAINT automation_rules_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.escalation_rules
    ADD CONSTRAINT escalation_rules_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.gst_portal_snapshots
    ADD CONSTRAINT gst_portal_snapshots_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.gst_sync_jobs
    ADD CONSTRAINT gst_sync_jobs_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.reminder_settings
    ADD CONSTRAINT reminder_settings_pkey PRIMARY KEY (firm_id);
ALTER TABLE ONLY public.task_escalations
    ADD CONSTRAINT task_escalations_pkey PRIMARY KEY (id);
CREATE INDEX idx_assignment_rules_firm_id ON public.assignment_rules USING btree (firm_id);
CREATE INDEX idx_assignment_rules_recurring_config_id ON public.assignment_rules USING btree (recurring_config_id);
CREATE INDEX idx_automation_rules_firm ON public.automation_rules USING btree (firm_id) WHERE (is_enabled = true);
CREATE INDEX idx_escalation_rules_firm_id ON public.escalation_rules USING btree (firm_id);
CREATE INDEX idx_gst_portal_snapshots_firm_client ON public.gst_portal_snapshots USING btree (firm_id, client_id, snapshot_type);
CREATE INDEX idx_gst_sync_jobs_firm_client ON public.gst_sync_jobs USING btree (firm_id, client_id);
CREATE INDEX idx_task_escalations_task_id ON public.task_escalations USING btree (task_id);
CREATE TRIGGER row_client_in_firm_ins AFTER INSERT ON public.gst_portal_snapshots REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION public.assert_inserted_rows_name_a_client_of_their_firm();
CREATE TRIGGER row_client_in_firm_ins AFTER INSERT ON public.gst_sync_jobs REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION public.assert_inserted_rows_name_a_client_of_their_firm();
CREATE TRIGGER row_client_in_firm_upd BEFORE UPDATE OF client_id, firm_id ON public.gst_portal_snapshots FOR EACH ROW WHEN (((old.client_id IS DISTINCT FROM new.client_id) OR (old.firm_id IS DISTINCT FROM new.firm_id))) EXECUTE FUNCTION public.assert_updated_row_names_a_client_of_its_firm();
CREATE TRIGGER row_client_in_firm_upd BEFORE UPDATE OF client_id, firm_id ON public.gst_sync_jobs FOR EACH ROW WHEN (((old.client_id IS DISTINCT FROM new.client_id) OR (old.firm_id IS DISTINCT FROM new.firm_id))) EXECUTE FUNCTION public.assert_updated_row_names_a_client_of_its_firm();
CREATE TRIGGER row_ledger_account_account_id_ins AFTER INSERT ON public.account_group_mappings REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION public.assert_inserted_rows_name_a_ledger_account_of_their_client('account_id', '', '', 'firm');
CREATE TRIGGER row_ledger_account_account_id_upd BEFORE UPDATE OF account_id, firm_id ON public.account_group_mappings FOR EACH ROW WHEN (((old.account_id IS DISTINCT FROM new.account_id) OR (old.firm_id IS DISTINCT FROM new.firm_id))) EXECUTE FUNCTION public.assert_updated_row_names_a_ledger_account_of_its_client('account_id', '', '', 'firm');
CREATE TRIGGER row_member_in_firm_ins AFTER INSERT ON public.gst_sync_jobs REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION public.assert_inserted_rows_name_a_member_of_their_firm('triggered_by');
CREATE TRIGGER row_member_in_firm_upd BEFORE UPDATE OF firm_id, triggered_by ON public.gst_sync_jobs FOR EACH ROW WHEN (((old.firm_id IS DISTINCT FROM new.firm_id) OR (old.triggered_by IS DISTINCT FROM new.triggered_by))) EXECUTE FUNCTION public.assert_updated_row_names_a_member_of_its_firm('triggered_by');
CREATE TRIGGER trg_audit_capture AFTER INSERT OR DELETE OR UPDATE ON public.account_group_mappings FOR EACH ROW EXECUTE FUNCTION public.audit_capture();
CREATE TRIGGER trg_audit_capture AFTER INSERT OR DELETE OR UPDATE ON public.assignment_rules FOR EACH ROW EXECUTE FUNCTION public.audit_capture();
CREATE TRIGGER trg_audit_capture AFTER INSERT OR DELETE OR UPDATE ON public.automation_executions FOR EACH ROW EXECUTE FUNCTION public.audit_capture();
CREATE TRIGGER trg_audit_capture AFTER INSERT OR DELETE OR UPDATE ON public.automation_rules FOR EACH ROW EXECUTE FUNCTION public.audit_capture();
CREATE TRIGGER trg_audit_capture AFTER INSERT OR DELETE OR UPDATE ON public.escalation_rules FOR EACH ROW EXECUTE FUNCTION public.audit_capture();
ALTER TABLE ONLY public.assignment_rules
    ADD CONSTRAINT assignment_rules_recurring_config_id_fkey FOREIGN KEY (recurring_config_id) REFERENCES public.task_recurring_configs(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.automation_executions
    ADD CONSTRAINT automation_executions_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id);
ALTER TABLE ONLY public.automation_executions
    ADD CONSTRAINT automation_executions_rule_id_fkey FOREIGN KEY (rule_id) REFERENCES public.automation_rules(id);
ALTER TABLE ONLY public.automation_rules
    ADD CONSTRAINT automation_rules_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id);
ALTER TABLE ONLY public.escalation_rules
    ADD CONSTRAINT escalation_rules_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.gst_portal_snapshots
    ADD CONSTRAINT gst_portal_snapshots_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id);
ALTER TABLE ONLY public.gst_portal_snapshots
    ADD CONSTRAINT gst_portal_snapshots_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id);
ALTER TABLE ONLY public.gst_portal_snapshots
    ADD CONSTRAINT gst_portal_snapshots_sync_job_id_fkey FOREIGN KEY (sync_job_id) REFERENCES public.gst_sync_jobs(id) ON DELETE SET NULL;
ALTER TABLE ONLY public.gst_sync_jobs
    ADD CONSTRAINT gst_sync_jobs_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id);
ALTER TABLE ONLY public.gst_sync_jobs
    ADD CONSTRAINT gst_sync_jobs_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id);
ALTER TABLE ONLY public.gst_sync_jobs
    ADD CONSTRAINT gst_sync_jobs_triggered_by_fkey FOREIGN KEY (triggered_by) REFERENCES public.users(id);
ALTER TABLE ONLY public.reminder_settings
    ADD CONSTRAINT reminder_settings_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.task_escalations
    ADD CONSTRAINT task_escalations_escalation_rule_id_fkey FOREIGN KEY (escalation_rule_id) REFERENCES public.escalation_rules(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.task_escalations
    ADD CONSTRAINT task_escalations_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.tasks(id) ON DELETE CASCADE;
ALTER TABLE public.account_group_mappings ENABLE ROW LEVEL SECURITY;
CREATE POLICY account_group_mappings_firm_isolation ON public.account_group_mappings USING ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id))) WITH CHECK ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)));
ALTER TABLE public.assignment_rules ENABLE ROW LEVEL SECURITY;
CREATE POLICY assignment_rules_own_firm ON public.assignment_rules USING ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)));
CREATE POLICY assignment_rules_parent_visible ON public.assignment_rules AS RESTRICTIVE USING ((EXISTS ( SELECT 1
   FROM public.task_recurring_configs p
  WHERE (p.id = assignment_rules.recurring_config_id)))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.task_recurring_configs p
  WHERE (p.id = assignment_rules.recurring_config_id))));
ALTER TABLE public.automation_executions ENABLE ROW LEVEL SECURITY;
CREATE POLICY automation_executions_read_tier ON public.automation_executions AS RESTRICTIVE FOR SELECT TO authenticated USING ((( SELECT public.my_permission('automation'::text, 'read'::text, 'Manager'::text) AS my_permission) OR ( SELECT public.my_permission('automation'::text, 'write'::text, 'Partner'::text) AS my_permission) OR ( SELECT public.my_permission('client'::text, 'write'::text, 'Manager'::text) AS my_permission) OR ( SELECT public.my_permission('document'::text, 'write'::text, 'Executive'::text) AS my_permission) OR ( SELECT public.my_permission('engagement'::text, 'write'::text, 'Manager'::text) AS my_permission) OR ( SELECT public.my_permission('pipeline'::text, 'write'::text, 'Manager'::text) AS my_permission) OR ( SELECT public.my_permission('task'::text, 'write'::text, 'Executive'::text) AS my_permission) OR ( SELECT public.my_permission('team'::text, 'write'::text, 'Partner'::text) AS my_permission)));
ALTER TABLE public.automation_rules ENABLE ROW LEVEL SECURITY;
CREATE POLICY automation_rules_own_firm ON public.automation_rules TO authenticated USING ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id))) WITH CHECK ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)));
CREATE POLICY automation_rules_read_tier ON public.automation_rules AS RESTRICTIVE FOR SELECT TO authenticated USING ((( SELECT public.my_permission('automation'::text, 'read'::text, 'Manager'::text) AS my_permission) OR ( SELECT public.my_permission('automation'::text, 'write'::text, 'Partner'::text) AS my_permission) OR ( SELECT public.my_permission('firm'::text, 'admin'::text, 'Partner'::text) AS my_permission)));
ALTER TABLE public.escalation_rules ENABLE ROW LEVEL SECURITY;
CREATE POLICY escalation_rules_own_firm ON public.escalation_rules USING ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)));
CREATE POLICY firm_isolation ON public.automation_executions TO authenticated USING ((EXISTS ( SELECT 1
   FROM public.automation_rules ar
  WHERE ((ar.id = automation_executions.rule_id) AND (ar.firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)))))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.automation_rules ar
  WHERE ((ar.id = automation_executions.rule_id) AND (ar.firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id))))));
CREATE POLICY firm_isolation ON public.gst_portal_snapshots USING ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)));
CREATE POLICY firm_isolation ON public.gst_sync_jobs USING ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)));
CREATE POLICY firm_reminder_settings ON public.reminder_settings TO authenticated USING ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id))) WITH CHECK ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)));
ALTER TABLE public.gst_portal_snapshots ENABLE ROW LEVEL SECURITY;
CREATE POLICY gst_portal_snapshots_assignment_scope ON public.gst_portal_snapshots AS RESTRICTIVE USING (COALESCE((((client_id)::text IS NULL) OR (( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IN ( SELECT public.my_assigned_client_ids() AS my_assigned_client_ids))), false)) WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IN ( SELECT public.my_assigned_client_ids() AS my_assigned_client_ids))), false));
CREATE POLICY gst_portal_snapshots_ro_delete ON public.gst_portal_snapshots AS RESTRICTIVE FOR DELETE TO authenticated USING (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
CREATE POLICY gst_portal_snapshots_ro_insert ON public.gst_portal_snapshots AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
CREATE POLICY gst_portal_snapshots_ro_update ON public.gst_portal_snapshots AS RESTRICTIVE FOR UPDATE TO authenticated USING (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false)) WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
ALTER TABLE public.gst_sync_jobs ENABLE ROW LEVEL SECURITY;
CREATE POLICY gst_sync_jobs_assignment_scope ON public.gst_sync_jobs AS RESTRICTIVE USING (COALESCE((((client_id)::text IS NULL) OR (( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IN ( SELECT public.my_assigned_client_ids() AS my_assigned_client_ids))), false)) WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IN ( SELECT public.my_assigned_client_ids() AS my_assigned_client_ids))), false));
CREATE POLICY gst_sync_jobs_ro_delete ON public.gst_sync_jobs AS RESTRICTIVE FOR DELETE TO authenticated USING (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
CREATE POLICY gst_sync_jobs_ro_insert ON public.gst_sync_jobs AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
CREATE POLICY gst_sync_jobs_ro_update ON public.gst_sync_jobs AS RESTRICTIVE FOR UPDATE TO authenticated USING (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false)) WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
ALTER TABLE public.reminder_settings ENABLE ROW LEVEL SECURITY;
CREATE POLICY reminder_settings_read_tier ON public.reminder_settings AS RESTRICTIVE FOR SELECT TO authenticated USING ((( SELECT public.my_permission('billing'::text, 'read'::text, 'Partner'::text) AS my_permission) OR ( SELECT public.my_permission('billing'::text, 'write'::text, 'Partner'::text) AS my_permission) OR ( SELECT public.my_permission('invoice'::text, 'write'::text, 'Executive'::text) AS my_permission)));
ALTER TABLE public.task_escalations ENABLE ROW LEVEL SECURITY;
CREATE POLICY task_escalations_read_tier ON public.task_escalations AS RESTRICTIVE FOR SELECT TO authenticated USING ((( SELECT public.my_permission('task'::text, 'write'::text, 'Executive'::text) AS my_permission) OR ( SELECT public.my_permission('team'::text, 'write'::text, 'Partner'::text) AS my_permission)));
CREATE POLICY task_escalations_via_task ON public.task_escalations USING ((EXISTS ( SELECT 1
   FROM public.tasks t
  WHERE ((t.id = task_escalations.task_id) AND (t.firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id))))));
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.account_group_mappings TO service_role;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.assignment_rules TO service_role;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.automation_executions TO service_role;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.automation_rules TO service_role;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.escalation_rules TO service_role;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.gst_portal_snapshots TO service_role;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.gst_sync_jobs TO service_role;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.reminder_settings TO service_role;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.task_escalations TO service_role;
REVOKE ALL ON public.task_escalations FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.escalation_rules FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.assignment_rules FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.automation_executions FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.automation_rules FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.account_group_mappings FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.gst_portal_snapshots FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.gst_sync_jobs FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.reminder_settings FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.accounts_named_elsewhere(p_firm_id uuid, p_account_ids uuid[])
RETURNS TABLE (account_id uuid, named_by text)
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $$
  WITH a AS (
    SELECT c.id FROM public.chart_of_accounts c WHERE c.firm_id = p_firm_id AND c.id = ANY (p_account_ids)
  ), said (account_id, named_by) AS (
    SELECT a.id, 'entries' FROM a WHERE EXISTS (
      SELECT 1 FROM public.journal_lines l JOIN public.journal_entries je ON je.id = l.journal_entry_id
       WHERE l.account_id = a.id AND je.deleted_at IS NULL AND COALESCE(je.source_type, '') <> 'TrialBalance')
    UNION ALL SELECT a.id, 'opening_entries' FROM a WHERE EXISTS (
      SELECT 1 FROM public.journal_lines l JOIN public.journal_entries je ON je.id = l.journal_entry_id
       WHERE l.account_id = a.id AND (je.deleted_at IS NOT NULL OR COALESCE(je.source_type, '') = 'TrialBalance'))
    UNION ALL SELECT a.id, 'bank_account' FROM a JOIN public.bank_accounts x ON x.coa_account_id = a.id
    UNION ALL SELECT a.id, 'bank_lines' FROM a JOIN public.bank_transactions x ON a.id IN (x.account_id, x.draft_account_id)
    UNION ALL SELECT a.id, 'bank_lines' FROM a JOIN public.bank_transaction_splits x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'bank_rule' FROM a JOIN public.bank_matching_rules x ON x.suggested_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_bill_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_order_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_bill_landed_costs x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.bills_of_entry x ON a.id IN (x.duty_expense_account_id, x.payment_account_id, x.tax_waiting_account_id, x.duty_paid_from_account_id, x.duty_interest_account_id)
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.customs_duty_refunds x ON a.id IN (x.received_in_account_id, x.credit_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.client_sales_invoice_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.credit_note_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.sales_debit_note_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'stock_item' FROM a JOIN public.service_catalogue x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'fixed_asset' FROM a JOIN public.fixed_assets x ON x.accumulated_account_id = a.id
    UNION ALL SELECT a.id, 'schedule' FROM a JOIN public.recurring_journal_template_lines x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'schedule' FROM a JOIN public.recurring_purchase_bill_template_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'production' FROM a JOIN public.manufacturing_ledgers x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'production' FROM a JOIN public.production_voucher_costs x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'year_end' FROM a JOIN public.year_end_adjustments x ON a.id IN (x.debit_account_id, x.credit_account_id)
    UNION ALL SELECT a.id, 'year_end' FROM a JOIN public.account_group_mappings x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'budget' FROM a JOIN public.account_budgets x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'budget' FROM a JOIN public.cost_centre_budgets x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'cost_centre_rule' FROM a JOIN public.cost_centre_split_rules x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.goods_accrual_lines x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'loan' FROM a JOIN public.loan_schedules x ON a.id IN (x.principal_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'account_under_it' FROM a JOIN public.chart_of_accounts x ON x.parent_id = a.id
  )
  SELECT DISTINCT said.account_id, said.named_by FROM said;
$$;

REVOKE ALL ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) TO service_role;

COMMIT;
