-- Rollback of migration 843: puts back the twins it dropped, each where its table exists, with the definition it had (production's
-- for the thirteen, the migrations' for the six). Nothing is lost by the drop or by this: an index holds no data of its own.

BEGIN;

CREATE INDEX IF NOT EXISTS idx_audit_log_firm ON public.audit_log USING btree (firm_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_einvoice_client ON public.einvoice_records USING btree (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_eway_bill_client ON public.eway_bill_records USING btree (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_26as_recon_client_fy ON public.form_26as_reconciliations USING btree (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_26as_records_upload ON public.form_26as_records USING btree (upload_id);
CREATE INDEX IF NOT EXISTS idx_gst_snapshots_client ON public.gst_portal_snapshots USING btree (firm_id, client_id, snapshot_type);
CREATE INDEX IF NOT EXISTS idx_gst_sync_jobs_client ON public.gst_sync_jobs USING btree (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_itr_filings_client_fy ON public.itr_filings USING btree (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_tally_jobs_firm ON public.tally_migration_jobs USING btree (firm_id);
CREATE INDEX IF NOT EXISTS idx_deduction_claims_client_fy ON public.tax_deduction_claims USING btree (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_tax_disallowances_client_fy ON public.tax_disallowances USING btree (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_wf_schedules_active_next ON public.workflow_schedules USING btree (next_run_at) WHERE (is_active = true);
CREATE INDEX IF NOT EXISTS idx_xbrl_packages_client_fy ON public.xbrl_packages USING btree (firm_id, client_id, financial_year);

CREATE INDEX IF NOT EXISTS idx_bank_transactions_statement_id ON public.bank_transactions USING btree (statement_id);
CREATE INDEX IF NOT EXISTS idx_bank_txns_statement ON public.bank_transactions USING btree (statement_id);
CREATE INDEX IF NOT EXISTS idx_journal_lines_entry ON public.journal_lines USING btree (journal_entry_id);
CREATE INDEX IF NOT EXISTS idx_notifications_firm_id ON public.notifications USING btree (firm_id);
CREATE INDEX IF NOT EXISTS idx_timeline_entity ON public.client_timeline_events USING btree (entity_type, entity_id) WHERE (entity_id IS NOT NULL);
CREATE INDEX IF NOT EXISTS idx_user_capacity_firm_id ON public.user_capacity USING btree (firm_id);

COMMIT;
