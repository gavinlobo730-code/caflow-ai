-- Migration 902: the income-tax working tables are written by the API only (ledger POST-A-008, the income-tax tranche, part 2 of 2).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- Eleven income-tax tables are granted to the signed-in role behind policies that ask the firm and the client assignment and no role tier:
-- `ais_uploads`, `ais_records` and `ais_reconciliations` (the Annual Information Statement a CA reconciles against the books),
-- `ais_computation_decisions` (which AIS lines the CA took into the computation), `form_26as_records` (the 26AS credits and their
-- reconciliation outcome), `income_tax_asset_blocks` (the s.32 blocks and the return row each is declared on), `income_tax_worksheets` (the
-- house-property and capital-gains workings), `itr_filing_versions` (each version of a return's JSON), `tax_deduction_claims` (the Chapter VI-A
-- claims), and `it_deductions` and `tax_notices`, which nothing reads or writes. Production granted `authenticated` INSERT, UPDATE, DELETE and
-- TRUNCATE on all eleven and `anon` TRUNCATE (read on 25-12-2026). The browser writes none of them, so a hand-made PostgREST request from a
-- signed-in session was the only user of the grant, and a Reviewer assigned to a client, who writes nothing through the API, could rewrite the
-- AIS working a s.143(1)(a) adjustment is answered from, or add a deduction claim. Found through POST-A-008's list of the tables a signed-in
-- session reaches outside the access matrix.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
-- The API's writers moved onto the privileged client first (part 1, 15-11-2026, held over the source by
-- `tests/test_the_income_tax_working_tables_are_written_with_the_privileged_client.py`). This migration then REVOKES INSERT, UPDATE, DELETE and
-- TRUNCATE on the eleven tables from `authenticated`, `anon` and PUBLIC and checks the EFFECTIVE privilege (table level, column level, through
-- PUBLIC) and that `service_role` kept its writes. Reading and the row policies are untouched, so a member still reads the rows of the clients
-- they are assigned to. The closing check is migration 595's.
--
-- DEPLOY ORDER: part 1 reached production in November 2026, so no API instance still writes these tables with the caller's own sign-in.
--
-- THE REVOKES ARE WRITTEN OUT, ONE STATEMENT A TABLE, and not built in a loop as migration 595's were: the comparison of production's grants with
-- the migrations' (tests/test_the_grants_match_production_pg.py, 24-12-2026) excuses a table a migration above its snapshot revokes on by
-- reading the statement, and a statement assembled by format() names no table it can read. All eleven tables exist in production (read on
-- 25-12-2026) and on a database built from the migrations (014, 035, 156, 352, 357 and 455 create them), so no statement can miss its table.
--
-- Idempotent. Reversible: 902_..._rollback.sql restores the verbs production held.

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.ais_uploads FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.ais_records FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.ais_reconciliations FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.ais_computation_decisions FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.form_26as_records FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.income_tax_asset_blocks FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.income_tax_worksheets FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.itr_filing_versions FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.tax_deduction_claims FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.it_deductions FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.tax_notices FROM PUBLIC, authenticated, anon;

DO $$
DECLARE
    t text;
    r text;
    verb text;
BEGIN
    FOREACH t IN ARRAY ARRAY['ais_uploads', 'ais_records', 'ais_reconciliations', 'ais_computation_decisions', 'form_26as_records', 'income_tax_asset_blocks', 'income_tax_worksheets', 'itr_filing_versions', 'tax_deduction_claims', 'it_deductions', 'tax_notices'] LOOP
        FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
            FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
                IF has_table_privilege(r, format('public.%I', t), verb) THEN
                    RAISE EXCEPTION 'migration 902: % still holds % on %', r, verb, t;
                END IF;
            END LOOP;
            IF has_any_column_privilege(r, format('public.%I', t), 'INSERT')
               OR has_any_column_privilege(r, format('public.%I', t), 'UPDATE') THEN
                RAISE EXCEPTION 'migration 902: % still holds a column-level write privilege on %', r, t;
            END IF;
        END LOOP;
        IF NOT has_table_privilege('service_role', format('public.%I', t), 'INSERT')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'UPDATE')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'DELETE') THEN
            RAISE EXCEPTION 'migration 902: service_role lost its write on %', t;
        END IF;
    END LOOP;
END $$;
