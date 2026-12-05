-- Migration 806: a signed-in session reads and writes none of the five tables the API alone uses (POST-A-605).
--
-- WHAT WAS LEFT
--   Every screen reads and writes `scheduled_reports` (PRE-B-002), `tax_audits`, `loans`, `fixed_deposits` and
--   `tax_planning_records` (POST-B-014) through the API, and the API's own readers of them read through its privileged client
--   (the change before this one, POST-A-605's code half). The signed-in role still held SELECT, INSERT, UPDATE and DELETE on all
--   five, from migration 041 and later grants, so a hand-made PostgREST call by a member could write a schedule (its recipients
--   included), a tax-audit row, a loan, a deposit or a tax plan that the API's rules never judged, within what the row policies
--   allowed. The daily run and the Send judge every schedule again, so nothing wrong was mailed; this is the second lock, as
--   migrations 549, 550 and 551 were for the payroll, bank and document tables (POST-A-339).
--
-- WHAT THIS DOES
--   Revokes every table privilege on the five from PUBLIC, `authenticated` and `anon`, and then asks the EFFECTIVE privilege
--   (`has_table_privilege` and `has_any_column_privilege`, which see a grant that arrives through PUBLIC, through another role or
--   at column level) and refuses in words if any is left. The service role keeps SELECT, INSERT, UPDATE and DELETE, which is
--   checked too. The row policies stay as they are, as the lock behind this one.
--
-- DEPLOY ORDER: the API's readers moved to the privileged client in the change before this one, which must be deployed first.
-- Idempotent: a second run revokes nothing more and passes its checks.

BEGIN;

DO $$
DECLARE
    tables text[] := ARRAY['scheduled_reports', 'tax_audits', 'loans', 'fixed_deposits', 'tax_planning_records'];
    t text;
    r text;
    verb text;
BEGIN
    FOREACH t IN ARRAY tables LOOP
        EXECUTE format('REVOKE SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON public.%I FROM PUBLIC, authenticated, anon', t);
    END LOOP;
    FOREACH t IN ARRAY tables LOOP
        FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
            FOREACH verb IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
                IF has_table_privilege(r, format('public.%I', t), verb) THEN
                    RAISE EXCEPTION 'migration 806: % still holds % on %', r, verb, t;
                END IF;
            END LOOP;
            IF has_any_column_privilege(r, format('public.%I', t), 'SELECT')
               OR has_any_column_privilege(r, format('public.%I', t), 'INSERT')
               OR has_any_column_privilege(r, format('public.%I', t), 'UPDATE') THEN
                RAISE EXCEPTION 'migration 806: % still holds a column-level privilege on %', r, t;
            END IF;
        END LOOP;
        -- The API is unaffected: the service role keeps what it had.
        FOREACH verb IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE'] LOOP
            IF NOT has_table_privilege('service_role', format('public.%I', t), verb) THEN
                RAISE EXCEPTION 'migration 806: service_role no longer holds % on %', verb, t;
            END IF;
        END LOOP;
    END LOOP;
END $$;

COMMIT;
