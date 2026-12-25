-- Rollback of migration 903: gives `authenticated` back the write verbs production held on the seven tables on 25-12-2026 (INSERT, UPDATE and
-- DELETE; the row policies still decide which rows). TRUNCATE is not given back: a platform default PostgREST does not expose. The API's
-- privileged writes work either side.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['auto_journal_suggestions', 'client_health_overrides', 'engagement_letters', 'entity_client_links', 'health_dimension_scores', 'retainer_clients', 'user_notification_preferences'] LOOP
        IF to_regclass(format('public.%I', t)) IS NOT NULL THEN
            EXECUTE format('GRANT INSERT, UPDATE, DELETE ON public.%I TO authenticated', t);
        END IF;
    END LOOP;
END $$;
