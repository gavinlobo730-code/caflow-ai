-- Migration 797: a member a Partner makes read-only on a client reads that client and writes nothing in it (POST-B-345).
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THE OWNER DECIDED
-- ═══════════════════════════════════════════════════════════════════════════
-- On 30-11-2026 the owner chose one finer restriction beyond the role and the per-person grid: a Partner may make a member
-- READ-ONLY ON A NAMED CLIENT, while the member works normally on their other clients. Every member who is not a Partner reaches a
-- client through an assignment row (`user_client_assignments`, one per member and client; a Partner is firm-wide and has none),
-- so the restriction is a property of that row: the assignment says whether it is full or read-only.
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═══════════════════════════════════════════════════════════════════════════
-- 1. `user_client_assignments.access`, 'full' (the default, so every assignment that exists keeps exactly what it gives today)
--    or 'read_only'. Nothing here sets 'read_only': the API's assignment route does, for a Partner, in the change that ships after
--    this one.
--
-- 2. `public.my_read_only_client_ids()`: the clients the CALLER is assigned to read-only, as a set of text, in the shape of
--    `my_assigned_client_ids()` (migrations 526 and 530: SECURITY DEFINER so it reads the assignments whatever the caller's own
--    grants on them are, the firm checked on both sides of the join, no argument, so it is not one of the argument-taking definer
--    functions that must ask who is calling, migration 486). A Partner is never read-only: the set is empty for them whatever a
--    row says.
--
-- 3. Beside every `<prefix>_assignment_scope` policy (189 on a migration-built database: every client table, the clients table
--    itself keyed on its own id; the prefix is the table's name, or the shortened one five long tables already use), three
--    RESTRICTIVE policies for the signed-in role, named `<prefix>_ro_insert`, `_ro_update` and `_ro_delete` ("ro": a read-only
--    member; a longer suffix would run the longest names past Postgres's 63 characters), each
--
--        COALESCE(<column>::text IS NULL OR <column>::text NOT IN (SELECT public.my_read_only_client_ids()), false)
--
--    on the new row (insert, and an update's result) and on the old one (update, delete). SELECT is untouched: a read-only member
--    reads what their assignment already let them read. The set is an uncorrelated sub-select, planned once per statement, so the
--    rule costs no per-row function call (the shape migration 526 measured). A row with no client (a firm-level row) is not a
--    client's and is not refused. The column is read from the assignment policy itself, so the two can never key on different
--    columns, and the migration REFUSES (rolls back) if any assignment policy's column cannot be read, or if the count of new
--    policies is not three per table.
--
-- WHAT IT DOES NOT DO
--   * The tables that hang from a client's row with no client column of their own (document lines, allocations) carry no
--     assignment-scope policy and so get none of these: the API refuses a read-only member's write before it reaches them, and
--     since POST-A-339 the API writes them with its privileged client anyway. Row security is the second lock, as everywhere.
--   * It refuses nothing to anybody today: no row says 'read_only' until a Partner sets one.
--
-- WHAT A LATER MIGRATION MUST KNOW
--   Postgres refuses ALTER COLUMN ... TYPE on a column a policy names, so a migration that changes the type of a client table's
--   client column (or the clients table's id) drops and re-creates that table's three `_ro_` policies around the change, as
--   migration 293 did for the assignment scope.
--
-- PRODUCTION, read from its catalogue on 4-12-2026 (IST): 192 assignment-scope policies, one per table, every one in migration
-- 526's shape (three more tables than a migration-built database has, the known drift), no policy named `_ro_insert`,
-- `_ro_update` or `_ro_delete`, the longest new name 43 characters, and neither the column nor the function. So 576 policies
-- are expected there; the counts are asserted against what is found, not against a number written here.

-- The policies are made in a loop, so their names are declared here for the guard that compares the migrations with production
-- (`tests/test_guards_match_production_pg.py`), which treats a policy a newer migration creates as on its way:
-- guards in flight: policies named like _ro_(insert|update|delete)$

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.user_client_assignments
    ADD COLUMN IF NOT EXISTS access text NOT NULL DEFAULT 'full';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conname = 'user_client_assignments_access_check'
                      AND conrelid = 'public.user_client_assignments'::regclass) THEN
        ALTER TABLE public.user_client_assignments
            ADD CONSTRAINT user_client_assignments_access_check CHECK (access IN ('full', 'read_only'));
    END IF;
END $$;

CREATE OR REPLACE FUNCTION public.my_read_only_client_ids()
RETURNS SETOF text
LANGUAGE sql
STABLE SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $$
  SELECT a.client_id::text
    FROM public.user_client_assignments a
    JOIN public.clients c ON c.id = a.client_id AND c.firm_id = a.firm_id
   WHERE a.user_id = (SELECT public.get_my_user_id())
     AND a.firm_id = (SELECT public.get_my_firm_id())
     AND a.access = 'read_only'
     AND COALESCE((SELECT public.get_my_role()) <> 'Partner', true)
$$;

REVOKE ALL ON FUNCTION public.my_read_only_client_ids() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.my_read_only_client_ids() TO anon, authenticated, service_role;

DO $$
DECLARE
    r record;
    col text;
    rule text;
    made int := 0;
    tables int := 0;
BEGIN
    -- Every assignment-scope policy, read by its name's ending: five carry a shortened prefix because their table's name would
    -- run past 63 characters (`cwip_assignment_scope`, `eo_amendments_assignment_scope` ...), so the new policies take the
    -- POLICY's prefix and not the table's name, and every name stays inside the limit.
    FOR r IN
        SELECT c.relname AS tbl, left(p.polname, length(p.polname) - length('_assignment_scope')) AS prefix,
               pg_get_expr(p.polqual, p.polrelid) AS using_expr
          FROM pg_policy p
          JOIN pg_class c ON c.oid = p.polrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND p.polname LIKE '%\_assignment\_scope'
         ORDER BY c.relname
    LOOP
        col := (regexp_match(r.using_expr, '^COALESCE\(\(\(\(([a-z_][a-z_0-9]*)\)::text IS NULL\)'))[1];
        IF col IS NULL THEN
            RAISE EXCEPTION 'migration 797: the assignment-scope policy of % does not read as the 526 shape, so its column is unknown: %',
                r.tbl, r.using_expr;
        END IF;
        rule := format('COALESCE(((%1$I)::text IS NULL OR (%1$I)::text NOT IN (SELECT public.my_read_only_client_ids())), false)', col);
        tables := tables + 1;

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', r.prefix || '_ro_insert', r.tbl);
        EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK (%s)',
                       r.prefix || '_ro_insert', r.tbl, rule);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', r.prefix || '_ro_update', r.tbl);
        EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR UPDATE TO authenticated USING (%s) WITH CHECK (%s)',
                       r.prefix || '_ro_update', r.tbl, rule, rule);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', r.prefix || '_ro_delete', r.tbl);
        EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR DELETE TO authenticated USING (%s)',
                       r.prefix || '_ro_delete', r.tbl, rule);
        made := made + 3;
    END LOOP;

    IF tables = 0 THEN
        RAISE EXCEPTION 'migration 797: no assignment-scope policy was found, so nothing would be protected';
    END IF;
    IF (SELECT count(DISTINCT c.relname) FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND p.polname LIKE '%\_assignment\_scope') <> tables THEN
        RAISE EXCEPTION 'migration 797: a table carries more than one assignment-scope policy, so its read-only rule is ambiguous';
    END IF;
    IF (SELECT count(*) FROM pg_policy p JOIN pg_namespace n ON n.oid = (SELECT relnamespace FROM pg_class WHERE oid = p.polrelid)
         WHERE n.nspname = 'public' AND p.polname ~ '_ro_(insert|update|delete)$') <> 3 * tables THEN
        RAISE EXCEPTION 'migration 797: expected % read-only policies over % tables', 3 * tables, tables;
    END IF;
    RAISE NOTICE 'migration 797: % read-only policies over % client tables', made, tables;
END $$;
