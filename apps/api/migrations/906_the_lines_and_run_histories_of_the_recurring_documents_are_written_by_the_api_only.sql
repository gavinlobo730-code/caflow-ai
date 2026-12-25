-- Migration 906: the lines and the run histories of the recurring documents are written by the API only (ledger POST-A-008, the
-- recurring-document-records tranche, part 2 of 2).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- Migration 562 took the signed-in write away from the three recurring template tables. Their children kept it:
-- `recurring_invoice_template_lines` and `recurring_purchase_bill_template_lines` (the lines the next invoice or bill is generated from)
-- and `recurring_invoice_runs`, `recurring_journal_runs` and `recurring_purchase_bill_runs` (that an occurrence was generated, and what it
-- made) were granted to the signed-in role with INSERT, UPDATE, DELETE and TRUNCATE (and `anon` TRUNCATE; read from production on
-- 25-12-2026). The run tables' policies ask the firm and that the template is visible, and no permission: a member with no accounting
-- write could, with their own sign-in and a hand-made request, delete the run row that stops an occurrence being generated twice, or
-- write one so that an occurrence is never generated. The browser writes none of the five.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
-- REVOKES INSERT, UPDATE, DELETE and TRUNCATE on the five from `authenticated`, `anon` and PUBLIC, then checks the EFFECTIVE privilege
-- (table level, column level, through PUBLIC) and that `service_role` kept its writes: migration 595's closing check. Reading and the row
-- policies are untouched.
--
-- `billing_schedules` is NOT here, on purpose: its policy asks that the member is a Partner by role and its routes ask a permission a
-- Partner's tick can open, so moving its writers would choose between the two (ledger POST-A-879).
--
-- DEPLOY ORDER. Part 1 (every write to the five made with the API's privileged client) must be LIVE before this is applied: with
-- `USE_USER_JWT` on, a writer still on the caller's own client is refused the moment the grant goes.
-- `tests/test_the_recurring_document_records_are_written_with_the_privileged_client.py` holds part 1.
--
-- The REVOKEs are written out, one statement a table, for the reason migration 902 records: the comparison of production's grants with the
-- migrations' finds a table in flight by reading the statement.
--
-- Idempotent. Reversible: 906_..._rollback.sql restores the verbs production held.

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.recurring_invoice_runs FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.recurring_invoice_template_lines FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.recurring_journal_runs FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.recurring_purchase_bill_runs FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.recurring_purchase_bill_template_lines FROM PUBLIC, authenticated, anon;

DO $$
DECLARE
    t text;
    r text;
    verb text;
BEGIN
    FOREACH t IN ARRAY ARRAY['recurring_invoice_runs', 'recurring_invoice_template_lines', 'recurring_journal_runs', 'recurring_purchase_bill_runs', 'recurring_purchase_bill_template_lines'] LOOP
        FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
            FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
                IF has_table_privilege(r, format('public.%I', t), verb) THEN
                    RAISE EXCEPTION 'migration 906: % still holds % on %', r, verb, t;
                END IF;
            END LOOP;
            IF has_any_column_privilege(r, format('public.%I', t), 'INSERT')
               OR has_any_column_privilege(r, format('public.%I', t), 'UPDATE') THEN
                RAISE EXCEPTION 'migration 906: % still holds a column-level write privilege on %', r, t;
            END IF;
        END LOOP;
        IF NOT has_table_privilege('service_role', format('public.%I', t), 'INSERT')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'UPDATE')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'DELETE') THEN
            RAISE EXCEPTION 'migration 906: service_role lost its write on %', t;
        END IF;
    END LOOP;
END $$;
