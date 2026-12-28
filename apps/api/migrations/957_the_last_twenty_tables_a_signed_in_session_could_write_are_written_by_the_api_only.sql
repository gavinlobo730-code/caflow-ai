-- Migration 957: the last twenty tables a signed-in session could write, and no reviewed file observed, are written by the API only
-- (ledger POST-A-008, part 2 of 2 of its last tranche).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- PostgREST answers for every table `authenticated` is granted, whatever the screens use, so a member's own sign-in and a hand-made request
-- reached twenty tables no screen writes: who is a director of a client, what a health score was set to by hand, a client's proposals and
-- engagement letters, the onboarding checklists, what a Tally import made, the year-end checklist, the treaty rates the firm recorded, the
-- messages of a client's portal and the notifications. Their policies ask the firm and the assignment and, but for the letters, the
-- knowledge versions and the treaty rates, no permission: a Reviewer could switch off an override or delete a role.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
-- REVOKES INSERT, UPDATE, DELETE and TRUNCATE on the twenty from `authenticated`, `anon` and PUBLIC, then checks the EFFECTIVE privilege
-- (table level, column level, through PUBLIC) and that `service_role` kept its writes: migration 595's closing check. Reading and the row
-- policies are untouched. After it, a signed-in session writes only tables the role-by-table matrix observes.
--
-- DEPLOY ORDER. Part 1 (every write to the twenty made with the API's privileged client) must be LIVE before this is applied: with
-- `USE_USER_JWT` on, a writer still on the caller's own client is refused the moment the grant goes.
-- `tests/test_the_last_twenty_tables_a_signed_in_session_could_write_are_written_with_the_privileged_client.py` holds part 1.
--
-- The REVOKEs are written out, one statement a table, for the reason migration 902 records: the comparison of production's grants with the
-- migrations' finds a table in flight by reading the statement.
--
-- Idempotent. Reversible: 957_..._rollback.sql restores the verbs production held.

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.client_lifecycle_events FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.client_period_metrics FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.dtaa_treaty_rates FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.engagement_events FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.engagements FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.entity_roles FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.health_overrides FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.knowledge_article_versions FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.notifications FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.onboarding_checklist_steps FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.onboarding_checklists FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.onboarding_tasks FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.portal_messages FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.properties FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.proposals FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.related_party_loans FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.tally_migration_items FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.tally_migration_jobs FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.task_recurring_configs FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.year_end_checklist_items FROM PUBLIC, authenticated, anon;

DO $$
DECLARE
    t text;
    r text;
    verb text;
BEGIN
    FOREACH t IN ARRAY ARRAY['client_lifecycle_events', 'client_period_metrics', 'dtaa_treaty_rates', 'engagement_events', 'engagements', 'entity_roles', 'health_overrides', 'knowledge_article_versions', 'notifications', 'onboarding_checklist_steps', 'onboarding_checklists', 'onboarding_tasks', 'portal_messages', 'properties', 'proposals', 'related_party_loans', 'tally_migration_items', 'tally_migration_jobs', 'task_recurring_configs', 'year_end_checklist_items'] LOOP
        FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
            FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
                IF has_table_privilege(r, format('public.%I', t), verb) THEN
                    RAISE EXCEPTION 'migration 957: % still holds % on %', r, verb, t;
                END IF;
            END LOOP;
            IF has_any_column_privilege(r, format('public.%I', t), 'INSERT')
               OR has_any_column_privilege(r, format('public.%I', t), 'UPDATE') THEN
                RAISE EXCEPTION 'migration 957: % still holds a column-level write privilege on %', r, t;
            END IF;
        END LOOP;
        IF NOT has_table_privilege('service_role', format('public.%I', t), 'INSERT')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'UPDATE')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'DELETE') THEN
            RAISE EXCEPTION 'migration 957: service_role lost its write on %', t;
        END IF;
    END LOOP;
END $$;
