-- Migration 904: the accounting working tables are written by the API only (ledger POST-A-008, the accounting-working-tables tranche,
-- part 2 of 2).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- `account_budgets`, `cost_centres`, `capital_work_in_progress`, `cwip_additions`, `godowns`, `inventory_batches`,
-- `purchase_bill_landed_costs`, `schedule_iii_ratio_explanations`, `schedule_iii_ratio_inputs` and `schedule_iii_unbilled_reviews` were granted
-- to the signed-in role with INSERT, UPDATE, DELETE and TRUNCATE (and `anon` TRUNCATE; read from production on 25-12-2026). Their policies ask
-- the firm, the client assignment and that the member is not a Reviewer; none asks the per-person permission a Partner sets, which only the
-- API asks. So a member a Partner had blocked from accounting could, with their own sign-in and a hand-made request, change a client's
-- budget, close a godown, add a cost to an asset under construction, or rewrite the explanation of a ratio in a note a CA signs. The browser
-- writes none of the ten.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
-- REVOKES INSERT, UPDATE, DELETE and TRUNCATE on the ten from `authenticated`, `anon` and PUBLIC, then checks the EFFECTIVE privilege (table
-- level, column level, through PUBLIC) and that `service_role` kept its writes: migration 595's closing check. Reading and the row policies
-- are untouched, and the tenant triggers on the tables run for every writer as before.
--
-- DEPLOY ORDER. Part 1 (every write to the ten made with the API's privileged client, naming the firm and the client) must be LIVE before
-- this is applied: with `USE_USER_JWT` on, a writer still on the caller's own client is refused the moment the grant goes.
-- `tests/test_the_accounting_working_tables_are_written_with_the_privileged_client.py` holds part 1.
--
-- The REVOKEs are written out, one statement a table, for the reason migration 902 records: the comparison of production's grants with the
-- migrations' finds a table in flight by reading the statement.
--
-- Idempotent. Reversible: 904_..._rollback.sql restores the verbs production held.

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.account_budgets FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.capital_work_in_progress FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.cost_centres FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.cwip_additions FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.godowns FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.inventory_batches FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.purchase_bill_landed_costs FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.schedule_iii_ratio_explanations FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.schedule_iii_ratio_inputs FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.schedule_iii_unbilled_reviews FROM PUBLIC, authenticated, anon;

DO $$
DECLARE
    t text;
    r text;
    verb text;
BEGIN
    FOREACH t IN ARRAY ARRAY['account_budgets', 'capital_work_in_progress', 'cost_centres', 'cwip_additions', 'godowns', 'inventory_batches', 'purchase_bill_landed_costs', 'schedule_iii_ratio_explanations', 'schedule_iii_ratio_inputs', 'schedule_iii_unbilled_reviews'] LOOP
        FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
            FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
                IF has_table_privilege(r, format('public.%I', t), verb) THEN
                    RAISE EXCEPTION 'migration 904: % still holds % on %', r, verb, t;
                END IF;
            END LOOP;
            IF has_any_column_privilege(r, format('public.%I', t), 'INSERT')
               OR has_any_column_privilege(r, format('public.%I', t), 'UPDATE') THEN
                RAISE EXCEPTION 'migration 904: % still holds a column-level write privilege on %', r, t;
            END IF;
        END LOOP;
        IF NOT has_table_privilege('service_role', format('public.%I', t), 'INSERT')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'UPDATE')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'DELETE') THEN
            RAISE EXCEPTION 'migration 904: service_role lost its write on %', t;
        END IF;
    END LOOP;
END $$;
