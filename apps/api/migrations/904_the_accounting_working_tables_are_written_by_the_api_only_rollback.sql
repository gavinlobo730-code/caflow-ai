-- Rollback of migration 904: gives `authenticated` back the write verbs production held on the ten tables on 25-12-2026 (INSERT, UPDATE and
-- DELETE; the row policies still decide which rows). TRUNCATE is not given back: a platform default PostgREST does not expose. The API's
-- privileged writes work either side.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['account_budgets', 'capital_work_in_progress', 'cost_centres', 'cwip_additions', 'godowns', 'inventory_batches', 'purchase_bill_landed_costs', 'schedule_iii_ratio_explanations', 'schedule_iii_ratio_inputs', 'schedule_iii_unbilled_reviews'] LOOP
        IF to_regclass(format('public.%I', t)) IS NOT NULL THEN
            EXECUTE format('GRANT INSERT, UPDATE, DELETE ON public.%I TO authenticated', t);
        END IF;
    END LOOP;
END $$;
