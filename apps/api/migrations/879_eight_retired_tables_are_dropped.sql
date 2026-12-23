-- Migration 879: eight retired tables are dropped (POST-B-304, POST-B-303, POST-B-333).
--
-- WHAT WAS WRONG
--   Eight tables nothing reads or writes still stood in the database, some under a name that reads like the live one:
--     * public.sales_invoices: the invoices are public.client_sales_invoices; migration 166 had made this one read-only;
--     * public.client_health_scores: a client's score is on its health snapshot;
--     * public.ledger_balances: never read as a balance; the reports read account_period_balances;
--     * public.documents, public.document_extractions and public.document_risks: the second document store; the one kept is
--       public.client_documents, and the screens that wrote the other write it since migration 878's change;
--     * public.demo_filings: the browser-side filing demo deleted on 5 September 2026;
--     * public.reminders: a stub that sent nothing, deleted with migration 878's change.
--   The owner decided on 1-12-2026 to drop the dead tables once each was read and found empty.
--
-- WHAT WAS READ FIRST
--   Production, read-only, on 24-12-2026 (IST): 0 rows in each of the eight. Two foreign keys point at one of them, both from another of the
--   eight (document_extractions and document_risks to documents). No view is built on them and no function reads one. Their policies,
--   triggers and indexes go with them.
--
-- WHAT THIS DOES
--   Refuses if any of them holds a row, then drops each without CASCADE, so an object that came to depend on one since the read stops the
--   migration instead of going with it. IF EXISTS, so a database that never had one (or a second run) passes.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DO $$
DECLARE
    t text;
    held boolean;
BEGIN
    FOREACH t IN ARRAY ARRAY['sales_invoices', 'client_health_scores', 'ledger_balances', 'document_risks', 'document_extractions', 'documents',
                             'demo_filings', 'reminders'] LOOP
        IF to_regclass('public.' || t) IS NOT NULL THEN
            EXECUTE format('SELECT EXISTS (SELECT 1 FROM public.%I)', t) INTO held;
            IF held THEN
                RAISE EXCEPTION 'public.% holds a row, so it is not dropped. Read it first: every one of these was empty on 24-12-2026.', t;
            END IF;
        END IF;
    END LOOP;
END $$;

DROP TABLE IF EXISTS public.document_risks;
DROP TABLE IF EXISTS public.document_extractions;
DROP TABLE IF EXISTS public.documents;
DROP TABLE IF EXISTS public.sales_invoices;
DROP TABLE IF EXISTS public.client_health_scores;
DROP TABLE IF EXISTS public.ledger_balances;
DROP TABLE IF EXISTS public.demo_filings;
DROP TABLE IF EXISTS public.reminders;

COMMIT;
