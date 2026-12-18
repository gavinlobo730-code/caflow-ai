-- Rollback of migration 850: puts back the plain indexes a migration-built database had, with their definitions as read on
-- 18-12-2026. The two production-only names (idx_fp_firm, idx_pending_invites_token) are put back too, IF NOT EXISTS.

BEGIN;

CREATE INDEX IF NOT EXISTS idx_bonus_declarations_client_year ON public.bonus_declarations USING btree (firm_id, client_id, accounting_year);
CREATE INDEX IF NOT EXISTS idx_client_gst_turnover_client ON public.client_gst_turnover USING btree (client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_client_year_locks_lookup ON public.client_year_locks USING btree (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_dtaa_treaty_rates_lookup ON public.dtaa_treaty_rates USING btree (firm_id, country_code, nature);
CREATE INDEX IF NOT EXISTS firm_profiles_firm_id_idx ON public.firm_profiles USING btree (firm_id);
CREATE INDEX IF NOT EXISTS idx_fp_firm ON public.firm_profiles USING btree (firm_id);
CREATE INDEX IF NOT EXISTS idx_gstr9c_reconciliations_fy ON public.gstr9c_reconciliations USING btree (client_id, gstin, financial_year) WHERE (deleted_at IS NULL);
CREATE INDEX IF NOT EXISTS idx_itc_reversal_register_journal ON public.itc_reversal_register USING btree (journal_entry_id);
CREATE INDEX IF NOT EXISTS idx_itr_filing_versions_filing ON public.itr_filing_versions USING btree (itr_filing_id, version);
CREATE INDEX IF NOT EXISTS idx_pending_invites_token ON public.pending_invites USING btree (token);
CREATE INDEX IF NOT EXISTS idx_tax_snapshots_firm_client_fy ON public.tax_computation_snapshots USING btree (firm_id, client_id, financial_year, version DESC);

COMMIT;
