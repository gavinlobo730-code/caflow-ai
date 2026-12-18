-- Migration 850: no plain index repeats a unique index's columns (POST-A-740).
--
-- WHAT WAS WRONG
--   Migration 843 dropped indexes that were identical twins. A read-only look at production on 17-12-2026 (IST) after it found a
--   second kind of double: a plain index on the same columns as a unique index of the same table. The unique index already
--   serves every lookup the plain one could, so every write maintained an index nothing needed. The advisor does not flag these
--   (it compares identical indexes only).
--
-- WHAT WAS READ FIRST (18-12-2026, read-only)
--   * Production: nine exact pairs (bonus_declarations, client_gst_turnover, client_year_locks, dtaa_treaty_rates, firm_profiles,
--     gstr9c_reconciliations, itc_reversal_register, itr_filing_versions, pending_invites), and on tax_computation_snapshots a plain
--     index on the unique index's four columns with the last one sorted descending, which the unique index serves by scanning
--     backwards.
--   * A database built from every migration (the tests' own build): the same pairs, less pending_invites' (made out of band on
--     production), with firm_profiles' plain index under the name migration 059 gives it (production's is migration 070's).
--   * No code, test or later migration names any index dropped here; only the migrations that created them do.
--
-- WHAT THIS DOES
--   Drops each plain index, IF EXISTS, under both names where production and the migrations differ, keeping the unique index
--   beside it untouched. Not CONCURRENTLY: a migration is one transaction, and these tables
--   are small.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DROP INDEX IF EXISTS public.idx_bonus_declarations_client_year;  -- bonus_declarations_firm_id_client_id_accounting_year_key kept
DROP INDEX IF EXISTS public.idx_client_gst_turnover_client;      -- client_gst_turnover_client_id_financial_year_key kept
DROP INDEX IF EXISTS public.idx_client_year_locks_lookup;        -- client_year_locks_firm_id_client_id_financial_year_key kept
DROP INDEX IF EXISTS public.idx_dtaa_treaty_rates_lookup;        -- dtaa_treaty_rates_firm_id_country_code_nature_key kept
DROP INDEX IF EXISTS public.firm_profiles_firm_id_idx;           -- firm_profiles_firm_id_key kept (the migrations' name)
DROP INDEX IF EXISTS public.idx_fp_firm;                         -- firm_profiles_firm_id_key kept (production's name)
DROP INDEX IF EXISTS public.idx_gstr9c_reconciliations_fy;       -- uq_gstr9c_reconciliation kept (same columns, same WHERE)
DROP INDEX IF EXISTS public.idx_itc_reversal_register_journal;   -- uq_itc_reversal_register_journal kept
DROP INDEX IF EXISTS public.idx_itr_filing_versions_filing;      -- itr_filing_versions_itr_filing_id_version_key kept
DROP INDEX IF EXISTS public.idx_pending_invites_token;           -- pending_invites_token_key kept (production only)
DROP INDEX IF EXISTS public.idx_tax_snapshots_firm_client_fy;    -- tax_computation_snapshots_firm_id_client_id_financial_year__key kept

COMMIT;
