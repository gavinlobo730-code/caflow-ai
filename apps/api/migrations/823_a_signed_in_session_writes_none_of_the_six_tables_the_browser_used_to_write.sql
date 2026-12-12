-- Migration 823: a signed-in session writes none of the six tables the browser used to write (POST-A-619).
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═══════════════════════════════════════════════════════════════════════════
-- Until 12-12-2026 the browser wrote `clients` (the Clients page and its import), `customers` (the Sales page's switch),
-- `chart_of_accounts` (the chart import), `client_timeline_events` (the feed's pin) and `gstr1_returns` / `gstr3b_returns`
-- (the GST computation's save of a draft return) straight over PostgREST, where `rbac()`, the person's own permission grid and
-- the server's rules never run: only row security and the role tiers of migrations 260 and 261 stood between a signed-in
-- session and the table. A draft GST return is what a return is approved and filed from.
--
-- Each screen was moved to a server door first (POST-A-619, pull requests 1568 to 1570), and then every write statement the API
-- makes on these tables was moved to its privileged client carrying the signed-in person to the edit log (migration 547's
-- header), table by table (pull requests 1571 to 1573), each confined to its firm. Those changes shipped and ran BEFORE this
-- migration, because the old code against revoked grants fails with a permission error. No file in `apps/web` writes any of the
-- six now (`tests/test_direct_write_tables_are_role_guarded.py`), and no database function a signed-in role can execute writes
-- them (the firm purge and its steps, which do, run as their owner and are the platform administrator's alone).
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═══════════════════════════════════════════════════════════════════════════
-- REVOKE INSERT, UPDATE, DELETE and TRUNCATE from PUBLIC, `authenticated` and `anon` on the six tables, and check the EFFECTIVE
-- privilege (table level, column level, through PUBLIC). A table-level revoke also takes the column-level UPDATE of
-- `client_timeline_events.is_pinned` that migration 494 granted, and the check proves it. READING IS UNTOUCHED: every screen still
-- reads these tables with the person's own session, under the row policies. `service_role` is untouched, and the migration
-- refuses (rolls back) if it would be left without a privilege the API needs. THE ROW POLICIES STAY as the second lock, the way
-- migrations 499, 513 and 549 left theirs: a later migration that grants a list of tables again would undo a revoke and would not
-- undo a policy.
--
-- WHAT A SIGNED-IN SESSION NOW SEES: any INSERT, UPDATE or DELETE on one of the six is "permission denied for table" (SQLSTATE
-- 42501) instead of a row-security answer. A foreign-key cascade is not a privilege check, so nothing that cascades changes.
--
-- NOT HERE: `it_notices`, the one table the browser still writes, which POST-B-123 holds (it is to be merged into the notice
-- register the API owns, and its grant goes with that change).
--
-- DEPLOY ORDER: the API that runs today works either side of this migration. Idempotent. Reversible: the rollback restores the
-- verbs a database built from the migrations held before it.

DO $$
DECLARE
    tables text[] := ARRAY[
        'clients', 'customers', 'chart_of_accounts', 'client_timeline_events', 'gstr1_returns', 'gstr3b_returns'
    ];
    t text;
    r text;
    verb text;
BEGIN
    FOREACH t IN ARRAY tables LOOP
        EXECUTE format('REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.%I FROM PUBLIC, authenticated, anon', t);
    END LOOP;

    FOREACH t IN ARRAY tables LOOP
        FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
            FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
                IF has_table_privilege(r, format('public.%I', t), verb) THEN
                    RAISE EXCEPTION 'migration 823: % still holds % on %', r, verb, t;
                END IF;
            END LOOP;
            IF has_any_column_privilege(r, format('public.%I', t), 'INSERT')
               OR has_any_column_privilege(r, format('public.%I', t), 'UPDATE') THEN
                RAISE EXCEPTION 'migration 823: % still holds a column-level write privilege on %', r, t;
            END IF;
        END LOOP;
        -- Reading stays: the screens read these tables with the person's own session.
        IF NOT has_table_privilege('authenticated', format('public.%I', t), 'SELECT') THEN
            RAISE EXCEPTION 'migration 823: authenticated no longer reads %', t;
        END IF;
        -- The API is unaffected: the service role keeps what it had.
        FOREACH verb IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE'] LOOP
            IF NOT has_table_privilege('service_role', format('public.%I', t), verb) THEN
                RAISE EXCEPTION 'migration 823: service_role no longer holds % on %', verb, t;
            END IF;
        END LOOP;
    END LOOP;
END $$;
