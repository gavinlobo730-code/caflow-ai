-- Rollback of migration 906: gives `authenticated` back the write verbs production held on the five tables on 25-12-2026 (INSERT, UPDATE and
-- DELETE; the row policies still decide which rows). TRUNCATE is not given back: a platform default PostgREST does not expose. The API's
-- privileged writes work either side.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['recurring_invoice_runs', 'recurring_invoice_template_lines', 'recurring_journal_runs', 'recurring_purchase_bill_runs', 'recurring_purchase_bill_template_lines'] LOOP
        IF to_regclass(format('public.%I', t)) IS NOT NULL THEN
            EXECUTE format('GRANT INSERT, UPDATE, DELETE ON public.%I TO authenticated', t);
        END IF;
    END LOOP;
END $$;
