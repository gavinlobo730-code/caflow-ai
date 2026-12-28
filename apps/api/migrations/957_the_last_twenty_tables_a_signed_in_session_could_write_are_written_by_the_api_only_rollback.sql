-- Rollback of migration 957: gives `authenticated` back the write verbs production held on the five tables on 25-12-2026 (INSERT, UPDATE and
-- DELETE; the row policies still decide which rows). TRUNCATE is not given back: a platform default PostgREST does not expose. The API's
-- privileged writes work either side.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['client_lifecycle_events', 'client_period_metrics', 'dtaa_treaty_rates', 'engagement_events', 'engagements', 'entity_roles', 'health_overrides', 'knowledge_article_versions', 'notifications', 'onboarding_checklist_steps', 'onboarding_checklists', 'onboarding_tasks', 'portal_messages', 'properties', 'proposals', 'related_party_loans', 'tally_migration_items', 'tally_migration_jobs', 'task_recurring_configs', 'year_end_checklist_items'] LOOP
        IF to_regclass(format('public.%I', t)) IS NOT NULL THEN
            EXECUTE format('GRANT INSERT, UPDATE, DELETE ON public.%I TO authenticated', t);
        END IF;
    END LOOP;
END $$;
