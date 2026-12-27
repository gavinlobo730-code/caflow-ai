-- Migration 933: the second copy of a row-security rule is dropped, functions say where they look, and a retired table goes (POST-A-912, POST-A-941).
--
-- WHAT WAS FOUND (the first review of the live database, 27-12-2026 IST; docs/operations/database-review-log.md)
--   1. On about two dozen tables the same permissive rule was written twice under two names, most of them from before the migrations were compared with
--      production. Permissive policies are OR'd, so the second changes nothing and is worked out again for every query.
--   2. Some functions did not say which schema they look in. None runs as its owner and each already names its tables in full; this makes it a rule.
--   3. A trigger function could be called by name by anybody. Postgres refuses such a call by itself ("can only be called as a trigger"); a trigger needs
--      no EXECUTE to fire, so the permission was for nothing.
--   4. public.xbrl_tag_mappings, a table only production has: no migration creates it, nothing reads or writes it since POST-C-170, and it was read in
--      production the same day: no rows, nothing points at it and no view is built on it.
--
-- WHAT THIS DOES
--   Drops each second copy only where the one that stays says the same thing to at least the same people for at least the same commands, and STOPS
--   otherwise. Who may read or write a row is unchanged, which the role-by-table matrix proves. The staff rule beside the client portal's, and the rules
--   for the server's own role, are different rules and stay.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DO $$
DECLARE
    r      record;
    v_same boolean;
BEGIN
    FOR r IN
        SELECT * FROM (VALUES
            ('account_group_mappings', 'agm_firm', 'account_group_mappings_firm_isolation'),
            ('brought_forward_losses', 'firm_isolation_bf_losses', 'firm_isolation'),
            ('client_documents', 'firm_staff_delete_documents', 'client_documents_own_firm'),
            ('client_documents', 'firm_staff_insert_documents', 'client_documents_own_firm'),
            ('client_documents', 'firm_staff_see_documents', 'client_documents_own_firm'),
            ('einvoice_records', 'firm_isolation_einvoice', 'firm_isolation'),
            ('eway_bill_records', 'firm_isolation_eway_bills', 'firm_isolation'),
            ('financial_statement_versions', 'fsv_firm', 'financial_statement_versions_firm_isolation'),
            ('fixed_assets', 'firm_client_isolation', 'firm_staff_manage_assets'),
            ('form_26as_reconciliations', 'firm_isolation_26as_recon', 'firm_isolation'),
            ('form_26as_records', 'firm_isolation_26as_records', 'firm_isolation'),
            ('gst_portal_snapshots', 'firm_isolation_gst_snapshots', 'firm_isolation'),
            ('gst_sync_jobs', 'firm_isolation_gst_sync_jobs', 'firm_isolation'),
            ('itr_filing_versions', 'firm_isolation_itr_versions', 'firm_isolation'),
            ('itr_filings', 'firm_isolation_itr_filings', 'firm_isolation'),
            ('pending_invites', 'firm_isolation', 'pending_invites_own_firm'),
            ('tally_migration_items', 'firm_isolation_tally_items', 'firm_isolation'),
            ('tally_migration_jobs', 'firm_isolation_tally_jobs', 'firm_isolation'),
            ('tax_computation_snapshots', 'firm_isolation_tax_snapshots', 'firm_isolation'),
            ('tax_deduction_claims', 'firm_isolation_deduction_claims', 'firm_isolation'),
            ('tax_disallowances', 'firm_isolation_tax_disallowances', 'firm_isolation'),
            ('workflow_approvals', 'firm_isolation', 'workflow_approvals_firm_isolation'),
            ('workflow_executions', 'firm_isolation', 'workflow_executions_firm_isolation'),
            ('workflow_failures', 'firm_isolation', 'workflow_failures_firm_isolation'),
            ('workflow_instances', 'firm_isolation', 'workflow_instances_firm_isolation'),
            ('workflow_schedules', 'firm_isolation', 'workflow_schedules_firm_isolation'),
            ('xbrl_packages', 'firm_isolation_xbrl_packages', 'firm_isolation'),
            ('year_end_adjustments', 'yea_firm', 'year_end_adjustments_firm_isolation'),
            ('year_end_engagements', 'yee_firm', 'year_end_engagements_firm_isolation'),
            ('year_end_exports', 'yex_firm', 'year_end_exports_firm_isolation')
        ) AS v(tbl, dropped, kept)
    LOOP
        CONTINUE WHEN NOT EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = to_regclass('public.' || r.tbl) AND p.polname = r.dropped);

        SELECT EXISTS (
            SELECT 1 FROM pg_policy k JOIN pg_policy d ON d.polrelid = k.polrelid
             WHERE k.polrelid = to_regclass('public.' || r.tbl) AND k.polname = r.kept AND d.polname = r.dropped
               AND k.polpermissive AND d.polpermissive
               AND (k.polcmd = '*' OR k.polcmd = d.polcmd)
               AND (0 = ANY (k.polroles) OR k.polroles @> d.polroles)
               AND (d.polcmd = 'a' OR pg_get_expr(k.polqual, k.polrelid) = pg_get_expr(d.polqual, d.polrelid))
               AND (d.polcmd IN ('r', 'd')
                    OR pg_get_expr(COALESCE(k.polwithcheck, k.polqual), k.polrelid) = pg_get_expr(COALESCE(d.polwithcheck, d.polqual), d.polrelid))
        ) INTO v_same;
        IF NOT v_same THEN
            RAISE EXCEPTION 'migration 933: on % the policy % does not say what % says, so nothing is dropped', r.tbl, r.kept, r.dropped;
        END IF;
        EXECUTE format('DROP POLICY %I ON public.%I', r.dropped, r.tbl);
    END LOOP;
END $$;

DO $$
DECLARE
    f record;
BEGIN
    FOR f IN
        SELECT p.oid::regprocedure AS sig, p.prorettype = 'trigger'::regtype AS is_trigger,
               NOT EXISTS (SELECT 1 FROM unnest(COALESCE(p.proconfig, '{}')) c WHERE c LIKE 'search_path=%') AS unpinned
          FROM pg_proc p
         WHERE p.pronamespace = 'public'::regnamespace AND p.prokind = 'f'
           AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
    LOOP
        IF f.unpinned THEN
            EXECUTE format('ALTER FUNCTION %s SET search_path = public, pg_temp', f.sig);
        END IF;
        IF f.is_trigger THEN
            EXECUTE format('REVOKE EXECUTE ON FUNCTION %s FROM PUBLIC, anon, authenticated', f.sig);
        END IF;
    END LOOP;
END $$;

-- No CASCADE: something that came to depend on it since the read stops the migration instead of going with it.
DROP TABLE IF EXISTS public.xbrl_tag_mappings;

COMMIT;
