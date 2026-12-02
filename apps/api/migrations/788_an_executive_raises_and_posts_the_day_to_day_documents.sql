-- Migration 788: an Executive may raise and post the day-to-day documents, and pick or add the customer or supplier on them (ledger
-- POST-B-349, the owner's decision of 29-11-2026).
--
-- WHAT WAS WRONG. The permission table gave an Executive `invoice` `write`, so the menu and the buttons offered them New Invoice, New Bill and
-- Record Receipt, while every route that saves one asks `accounting` `write`, which only a Manager and above held: an Executive was offered
-- the work and refused it. The owner decided the question the other way from the recommendation (drafts only): "an Executive does all the
-- day-to-day work and posts it in full (sales invoices, purchase bills, receipts, payments, credit and debit notes and journals, and picking
-- or adding the customer or supplier), because a Manager hands the work down to the Executives; approving a GST or TDS return, recording it
-- as filed and locking a year stay with Managers and Partners; a Reviewer is read-only; a Partner can still untick any of it for one person."
--
-- WHAT THIS DOES. The API's own table (`core/permissions.py`) moves `accounting` `write` to Executive and above, and the customer and
-- supplier write routes ask `accounting` `write` instead of `client` `write` (which also governs the practice's CLIENT records, and stays a
-- Manager's). The database states the same tiers wherever it states them, because the API runs as the caller and row security and the
-- ledger functions' own caller check (`assert_caller_acts_for`, migration 486) would otherwise refuse what the API allowed:
--   * every row-security policy that asks my_permission('accounting','write','Manager') now asks it at 'Executive';
--   * the insert and update policies on `customers` and `vendors` ask my_permission('accounting','write','Executive') instead of
--     my_permission('client','write','Manager');
--   * the role-only policies migration 260 wrote for the two retired tables it gave to the same pair (`suppliers`, `msme_payments`) ask
--     my_permission('accounting','write','Executive') instead of my_role_at_least('Manager');
--   * the seven functions that name the pair in their caller check name it at Executive. They are rewritten FROM THE DATABASE'S OWN
--     DEFINITION (pg_get_functiondef), replacing that one string and the comment beside it, so nothing else in a body can be reverted by a
--     stale copy (the failure this repository records at migrations 384 and 786).
--
-- WHAT DOES NOT MOVE. `accounting` `approve` (reverse a posted entry, cancel a document, a year lock, and every manual journal where the firm
-- has a Partner approve them) stays a Partner's; `gst` `approve` and `tds` `approve` (approve a return, record it filed) stay a Manager's;
-- `client` `write` and `client` `delete` are untouched; a Reviewer holds no write. A person's own tick on the Team screen's grid still wins
-- over the role default in both places (`my_permission` reads `user_permissions` first), so a Partner can untick any of this for one person.
--
-- One transaction (the runner applies each file in one). Reversible: 788_..._rollback.sql restores the Manager tier and `client` `write` on
-- the two party tables. Idempotent: a second run finds nothing left to change.

DO $$
DECLARE
    r       record;
    v_using text;
    v_check text;
    v_sql   text;
BEGIN
    FOR r IN
        SELECT pol.polname, c.relname,
               pg_get_expr(pol.polqual, pol.polrelid)      AS using_expr,
               pg_get_expr(pol.polwithcheck, pol.polrelid) AS check_expr
          FROM pg_policy pol
          JOIN pg_class c     ON c.oid = pol.polrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND (COALESCE(pg_get_expr(pol.polqual, pol.polrelid), '') || COALESCE(pg_get_expr(pol.polwithcheck, pol.polrelid), ''))
               LIKE '%my_permission(''accounting''::text, ''write''::text, ''Manager''::text)%'
    LOOP
        v_using := replace(r.using_expr, 'my_permission(''accounting''::text, ''write''::text, ''Manager''::text)',
                                         'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)');
        v_check := replace(r.check_expr, 'my_permission(''accounting''::text, ''write''::text, ''Manager''::text)',
                                         'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)');
        v_sql := format('ALTER POLICY %I ON public.%I', r.polname, r.relname);
        IF v_using IS NOT NULL THEN v_sql := v_sql || format(' USING (%s)', v_using); END IF;
        IF v_check IS NOT NULL THEN v_sql := v_sql || format(' WITH CHECK (%s)', v_check); END IF;
        EXECUTE v_sql;
    END LOOP;

    -- The customer and supplier masters: insert and update ask the books' write pair, as their API routes now do. Delete is untouched.
    FOR r IN
        SELECT pol.polname, c.relname,
               pg_get_expr(pol.polqual, pol.polrelid)      AS using_expr,
               pg_get_expr(pol.polwithcheck, pol.polrelid) AS check_expr
          FROM pg_policy pol
          JOIN pg_class c     ON c.oid = pol.polrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relname IN ('customers', 'vendors')
           AND pol.polname IN ('customers_role_insert', 'customers_role_update', 'vendors_role_insert', 'vendors_role_update')
    LOOP
        v_using := replace(r.using_expr, 'my_permission(''client''::text, ''write''::text, ''Manager''::text)',
                                         'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)');
        v_check := replace(r.check_expr, 'my_permission(''client''::text, ''write''::text, ''Manager''::text)',
                                         'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)');
        v_sql := format('ALTER POLICY %I ON public.%I', r.polname, r.relname);
        IF v_using IS NOT NULL THEN v_sql := v_sql || format(' USING (%s)', v_using); END IF;
        IF v_check IS NOT NULL THEN v_sql := v_sql || format(' WITH CHECK (%s)', v_check); END IF;
        EXECUTE v_sql;
    END LOOP;

    -- The two retired tables migration 260 gave to `accounting` `write` with a role-only policy (`suppliers`, retired by 378, and
    -- `msme_payments`): nothing writes them, and they are to be dropped (POST-B-306), but while they exist their tier says the same thing.
    FOR r IN
        SELECT pol.polname, c.relname,
               pg_get_expr(pol.polqual, pol.polrelid)      AS using_expr,
               pg_get_expr(pol.polwithcheck, pol.polrelid) AS check_expr
          FROM pg_policy pol
          JOIN pg_class c     ON c.oid = pol.polrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relname IN ('suppliers', 'msme_payments')
           AND pol.polname IN ('suppliers_role_insert', 'suppliers_role_update', 'suppliers_role_delete',
                               'msme_payments_role_insert', 'msme_payments_role_update', 'msme_payments_role_delete')
    LOOP
        v_using := replace(r.using_expr, 'my_role_at_least(''Manager''::text)',
                                         'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)');
        v_check := replace(r.check_expr, 'my_role_at_least(''Manager''::text)',
                                         'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)');
        v_sql := format('ALTER POLICY %I ON public.%I', r.polname, r.relname);
        IF v_using IS NOT NULL THEN v_sql := v_sql || format(' USING (%s)', v_using); END IF;
        IF v_check IS NOT NULL THEN v_sql := v_sql || format(' WITH CHECK (%s)', v_check); END IF;
        EXECUTE v_sql;
    END LOOP;

    -- The seven functions whose caller check names the pair. Rewritten from their live definition, one string changed.
    FOR r IN
        SELECT p.oid, p.proname
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public'
           AND p.prosrc LIKE '%["accounting","write","Manager"]%'
    LOOP
        v_sql := pg_get_functiondef(r.oid);
        v_sql := replace(v_sql, '["accounting","write","Manager"]', '["accounting","write","Executive"]');
        v_sql := replace(v_sql, '-- accounting:write is Manager;', '-- accounting:write is Executive and above (migration 788);');
        EXECUTE v_sql;
    END LOOP;
END $$;

DO $$
DECLARE
    v_left text;
BEGIN
    SELECT string_agg(c.relname || '.' || pol.polname, ', ')
      INTO v_left
      FROM pg_policy pol JOIN pg_class c ON c.oid = pol.polrelid JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public'
       AND (COALESCE(pg_get_expr(pol.polqual, pol.polrelid), '') || COALESCE(pg_get_expr(pol.polwithcheck, pol.polrelid), ''))
           LIKE '%my_permission(''accounting''::text, ''write''::text, ''Manager''::text)%';
    IF v_left IS NOT NULL THEN
        RAISE EXCEPTION 'migration 788: these policies still ask accounting write at Manager: %', v_left;
    END IF;

    SELECT string_agg(p.proname, ', ')
      INTO v_left
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'public' AND p.prosrc LIKE '%["accounting","write","Manager"]%';
    IF v_left IS NOT NULL THEN
        RAISE EXCEPTION 'migration 788: these functions still ask accounting write at Manager: %', v_left;
    END IF;

    SELECT string_agg(c.relname || '.' || pol.polname, ', ')
      INTO v_left
      FROM pg_policy pol JOIN pg_class c ON c.oid = pol.polrelid JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relname IN ('customers', 'vendors')
       AND pol.polname IN ('customers_role_insert', 'customers_role_update', 'vendors_role_insert', 'vendors_role_update')
       AND (COALESCE(pg_get_expr(pol.polqual, pol.polrelid), '') || COALESCE(pg_get_expr(pol.polwithcheck, pol.polrelid), ''))
           NOT LIKE '%my_permission(''accounting''::text, ''write''::text, ''Executive''::text)%';
    IF v_left IS NOT NULL THEN
        RAISE EXCEPTION 'migration 788: these party policies do not ask accounting write at Executive: %', v_left;
    END IF;
END $$;
