-- Migration 843: no table carries two identical indexes (POST-A-738).
--
-- WHAT WAS WRONG
--   Supabase's performance advisor, read on production on 17-12-2026 (IST), listed thirteen tables carrying two indexes on the same
--   columns. Harmless to reads; every write maintained both. A database built from the migrations has five sets of its own.
--
-- WHAT WAS READ FIRST (17-12-2026, read-only)
--   * Production: in each of its thirteen pairs, one index is the one a migration creates and the other is not created by any
--     migration (made out of band); none of the thirteen is unique, primary or backs a constraint.
--   * A database built from every migration (the tests' own build): each of those thirteen pairs has only the migrations' index, and
--     five sets of its own are duplicated (bank_transactions.statement_id three times, and one pair each on client_timeline_events,
--     journal_lines, notifications and user_capacity), of which production holds exactly one each.
--   * No code, test or later migration names any index dropped here; only the migrations that created the five do.
--
-- WHAT THIS DOES
--   Drops, IF EXISTS, the production-only twin of each of the thirteen pairs (a no-op on a migration-built database) and the extra
--   twins of the five migration-made sets (a no-op on production), keeping on both sides the one index production and the migrations
--   share. After it, the two databases hold the same single index for each of these keys. Not CONCURRENTLY: a migration is one
--   transaction, and these tables are small.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

-- Production's out-of-band twins, the migrations' index kept beside each.
DROP INDEX IF EXISTS public.idx_audit_log_firm;              -- idx_audit_log_firm_created kept
DROP INDEX IF EXISTS public.idx_einvoice_client;             -- idx_einvoice_records_firm_client kept
DROP INDEX IF EXISTS public.idx_eway_bill_client;            -- idx_eway_bill_records_firm_client kept
DROP INDEX IF EXISTS public.idx_26as_recon_client_fy;        -- idx_form_26as_recons_firm_client kept
DROP INDEX IF EXISTS public.idx_26as_records_upload;         -- idx_form_26as_records_upload kept
DROP INDEX IF EXISTS public.idx_gst_snapshots_client;        -- idx_gst_portal_snapshots_firm_client kept
DROP INDEX IF EXISTS public.idx_gst_sync_jobs_client;        -- idx_gst_sync_jobs_firm_client kept
DROP INDEX IF EXISTS public.idx_itr_filings_client_fy;       -- idx_itr_filings_firm_client kept
DROP INDEX IF EXISTS public.idx_tally_jobs_firm;             -- idx_tally_migration_jobs_firm kept
DROP INDEX IF EXISTS public.idx_deduction_claims_client_fy;  -- idx_tax_deduction_claims_firm_client_fy kept
DROP INDEX IF EXISTS public.idx_tax_disallowances_client_fy; -- idx_tax_disallowances_firm_client_fy kept
DROP INDEX IF EXISTS public.idx_wf_schedules_active_next;    -- idx_wf_schedules_next kept
DROP INDEX IF EXISTS public.idx_xbrl_packages_client_fy;     -- idx_xbrl_packages_firm_client_fy kept

-- The migrations' own twins, production's one kept beside each.
DROP INDEX IF EXISTS public.idx_bank_txns_statement;             -- idx_bank_txn_statement kept
DROP INDEX IF EXISTS public.idx_bank_transactions_statement_id;  -- idx_bank_txn_statement kept
DROP INDEX IF EXISTS public.idx_timeline_entity;                 -- idx_client_timeline_events_entity kept
DROP INDEX IF EXISTS public.idx_journal_lines_entry;             -- idx_journal_lines_journal_entry_id kept
DROP INDEX IF EXISTS public.idx_notifications_firm_id;           -- idx_notifications_firm kept
DROP INDEX IF EXISTS public.idx_user_capacity_firm_id;           -- idx_user_capacity_firm kept

COMMIT;
