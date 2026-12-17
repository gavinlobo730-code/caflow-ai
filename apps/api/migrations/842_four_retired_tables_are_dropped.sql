-- Migration 842: four retired tables are dropped: suppliers, tds_section_limits, msme_payments and msme_vendors (POST-B-306).
--
-- WHAT WAS WRONG
--   Four tables were dead in code and only commented or ignored in the database, and no migration dropped them:
--     * public.suppliers, marked dead by migration 378: the supplier master is public.vendors, and /accounting/suppliers reads it
--       through /api/vendors;
--     * public.tds_section_limits, marked by migration 371 as NOT the TDS rate master: seeded once by 037 with pre-Finance-Act-2025
--       thresholds and pre-2024 rates, its name reads exactly like the authority (domain/tds/section_rates.py is the FY-versioned one),
--       which made it a trap for the next report or dropdown;
--     * public.msme_payments, with no reader or writer since the s.43B(h) working was derived from the purchase ledger;
--     * public.msme_vendors, with no reader at all.
--   The owner decided on 1-12-2026 to drop them once production was read.
--
-- WHAT WAS READ FIRST
--   Production, read-only, on 17-12-2026 (IST): suppliers 0 rows, msme_payments 0, msme_vendors 0, and tds_section_limits the 15 rows
--   migration 037 seeded (so nothing a CA typed is lost: those figures are in 037 itself). No foreign key points at any of them, no
--   view is built on them and no function names them. Their policies and triggers go with them. In the code, only comments and the
--   guard tests that kept them unread name them; those tests now hold that they are gone.
--
-- WHAT THIS DOES
--   Drops each, without CASCADE, so an object that came to depend on one since the read stops the migration instead of going
--   with it. IF EXISTS, so a database that never had one (or a second run) passes.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DROP TABLE IF EXISTS public.suppliers;
DROP TABLE IF EXISTS public.tds_section_limits;
DROP TABLE IF EXISTS public.msme_payments;
DROP TABLE IF EXISTS public.msme_vendors;

COMMIT;
