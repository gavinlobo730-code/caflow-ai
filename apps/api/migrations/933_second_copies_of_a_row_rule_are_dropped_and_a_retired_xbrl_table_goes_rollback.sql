-- Rollback of migration 933: the second copies come back as production had them on 27-12-2026, and xbrl_tag_mappings comes back EMPTY in production's shape,
-- with row security on and no grant (it held no row and nothing reads it). The functions keep the schema they look in, and a trigger function keeps no
-- EXECUTE for anybody signed in: nothing ever relied on either.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DO $$
DECLARE
    r      record;
    v_rule constant text := '(firm_id = (SELECT public.get_my_firm_id()))';
BEGIN
    FOR r IN
        SELECT * FROM (VALUES
            ('account_group_mappings', 'agm_firm', 'ALL', 'public', false),
            ('brought_forward_losses', 'firm_isolation_bf_losses', 'ALL', 'authenticated', true),
            ('client_documents', 'firm_staff_delete_documents', 'DELETE', 'authenticated', false),
            ('client_documents', 'firm_staff_insert_documents', 'INSERT', 'authenticated', true),
            ('client_documents', 'firm_staff_see_documents', 'SELECT', 'authenticated', false),
            ('einvoice_records', 'firm_isolation_einvoice', 'ALL', 'authenticated', true),
            ('eway_bill_records', 'firm_isolation_eway_bills', 'ALL', 'authenticated', true),
            ('financial_statement_versions', 'fsv_firm', 'ALL', 'public', false),
            ('fixed_assets', 'firm_client_isolation', 'SELECT', 'authenticated', false),
            ('form_26as_reconciliations', 'firm_isolation_26as_recon', 'ALL', 'authenticated', true),
            ('form_26as_records', 'firm_isolation_26as_records', 'ALL', 'authenticated', true),
            ('gst_portal_snapshots', 'firm_isolation_gst_snapshots', 'ALL', 'authenticated', true),
            ('gst_sync_jobs', 'firm_isolation_gst_sync_jobs', 'ALL', 'authenticated', true),
            ('itr_filing_versions', 'firm_isolation_itr_versions', 'ALL', 'authenticated', true),
            ('itr_filings', 'firm_isolation_itr_filings', 'ALL', 'authenticated', true),
            ('pending_invites', 'firm_isolation', 'ALL', 'public', false),
            ('tally_migration_items', 'firm_isolation_tally_items', 'ALL', 'authenticated', true),
            ('tally_migration_jobs', 'firm_isolation_tally_jobs', 'ALL', 'authenticated', true),
            ('tax_computation_snapshots', 'firm_isolation_tax_snapshots', 'ALL', 'authenticated', true),
            ('tax_deduction_claims', 'firm_isolation_deduction_claims', 'ALL', 'authenticated', true),
            ('tax_disallowances', 'firm_isolation_tax_disallowances', 'ALL', 'authenticated', true),
            ('workflow_approvals', 'firm_isolation', 'ALL', 'public', false),
            ('workflow_executions', 'firm_isolation', 'ALL', 'public', false),
            ('workflow_failures', 'firm_isolation', 'ALL', 'public', false),
            ('workflow_instances', 'firm_isolation', 'ALL', 'public', false),
            ('workflow_schedules', 'firm_isolation', 'ALL', 'public', false),
            ('xbrl_packages', 'firm_isolation_xbrl_packages', 'ALL', 'authenticated', true),
            ('year_end_adjustments', 'yea_firm', 'ALL', 'public', false),
            ('year_end_engagements', 'yee_firm', 'ALL', 'public', false),
            ('year_end_exports', 'yex_firm', 'ALL', 'public', false)
        ) AS v(tbl, name, cmd, who, checked)
    LOOP
        CONTINUE WHEN to_regclass('public.' || r.tbl) IS NULL;
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', r.name, r.tbl);
        EXECUTE format('CREATE POLICY %I ON public.%I FOR %s TO %s', r.name, r.tbl, r.cmd, r.who)
                || CASE WHEN r.cmd = 'INSERT' THEN '' ELSE ' USING ' || v_rule END
                || CASE WHEN r.checked THEN ' WITH CHECK ' || v_rule ELSE '' END;
    END LOOP;
END $$;

CREATE TABLE IF NOT EXISTS public.xbrl_tag_mappings (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id           UUID NOT NULL REFERENCES public.firms(id),
    taxonomy_version  TEXT NOT NULL DEFAULT 'MCA_2023',
    schedule_line     TEXT NOT NULL,
    xbrl_tag          TEXT NOT NULL,
    xbrl_label        TEXT NOT NULL,
    data_type         TEXT NOT NULL DEFAULT 'monetary',
    is_mandatory      BOOLEAN NOT NULL DEFAULT false,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (firm_id, taxonomy_version, schedule_line)
);
ALTER TABLE public.xbrl_tag_mappings ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.xbrl_tag_mappings FROM PUBLIC, anon, authenticated;

COMMIT;
