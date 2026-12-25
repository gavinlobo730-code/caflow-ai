-- Migration 903: seven tables no signed-in session writes are written by the API only (ledger POST-A-008, the tranche of tables with no
-- signed-in writer).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- Seven more tables on POST-A-008's list of the tables a signed-in session reaches outside the access matrix are granted to the signed-in role
-- with INSERT, UPDATE, DELETE and TRUNCATE (and `anon` TRUNCATE; read from production on 25-12-2026) although no signed-in session has a use for
-- the write:
--   * `auto_journal_suggestions`, `client_health_overrides`, `engagement_letters`, `entity_client_links`, `health_dimension_scores` and
--     `retainer_clients` are read and written by nothing: no line of the API or of the web app names them (an engagement letter is a row of
--     `engagements`; the table of this name was never used), and each holds no row in production;
--   * `user_notification_preferences` (which of the practice's mails a member has turned off) is read and written by the API's own client only
--     (`services/practice_mail_service`), behind the member's own request.
-- So a hand-made PostgREST request from a signed-in session was the grant's only possible user.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
-- REVOKES INSERT, UPDATE, DELETE and TRUNCATE on the seven from `authenticated`, `anon` and PUBLIC, then checks the EFFECTIVE privilege (table
-- level, column level, through PUBLIC) and that `service_role` kept its writes: migration 595's closing check. Reading and the row policies are
-- untouched. No writer has to move first, so there is no deploy order to keep.
--
-- The REVOKEs are written out, one statement a table, for the reason migration 902 records: the comparison of production's grants with the
-- migrations' finds a table in flight by reading the statement. All seven exist in production and on a database built from the migrations.
--
-- Idempotent. Reversible: 903_..._rollback.sql restores the verbs production held.

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.auto_journal_suggestions FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.client_health_overrides FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.engagement_letters FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.entity_client_links FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.health_dimension_scores FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.retainer_clients FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.user_notification_preferences FROM PUBLIC, authenticated, anon;

DO $$
DECLARE
    t text;
    r text;
    verb text;
BEGIN
    FOREACH t IN ARRAY ARRAY['auto_journal_suggestions', 'client_health_overrides', 'engagement_letters', 'entity_client_links', 'health_dimension_scores', 'retainer_clients', 'user_notification_preferences'] LOOP
        FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
            FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
                IF has_table_privilege(r, format('public.%I', t), verb) THEN
                    RAISE EXCEPTION 'migration 903: % still holds % on %', r, verb, t;
                END IF;
            END LOOP;
            IF has_any_column_privilege(r, format('public.%I', t), 'INSERT')
               OR has_any_column_privilege(r, format('public.%I', t), 'UPDATE') THEN
                RAISE EXCEPTION 'migration 903: % still holds a column-level write privilege on %', r, t;
            END IF;
        END LOOP;
        IF NOT has_table_privilege('service_role', format('public.%I', t), 'INSERT')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'UPDATE')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'DELETE') THEN
            RAISE EXCEPTION 'migration 903: service_role lost its write on %', t;
        END IF;
    END LOOP;
END $$;
