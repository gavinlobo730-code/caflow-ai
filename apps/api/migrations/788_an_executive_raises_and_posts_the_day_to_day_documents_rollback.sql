-- Rollback of migration 788: `accounting` `write` back to Manager and above wherever the database states it, and the customer and supplier
-- insert and update policies back on `client` `write` at Manager. Rewrites from the live definitions, as 788 did. Pair with reverting
-- `core/permissions.py` and the customer and supplier routes, or the API and the database will disagree.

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
               LIKE '%my_permission(''accounting''::text, ''write''::text, ''Executive''::text)%'
    LOOP
        IF r.relname IN ('customers', 'vendors')
           AND r.polname IN ('customers_role_insert', 'customers_role_update', 'vendors_role_insert', 'vendors_role_update') THEN
            v_using := replace(r.using_expr, 'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)',
                                             'my_permission(''client''::text, ''write''::text, ''Manager''::text)');
            v_check := replace(r.check_expr, 'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)',
                                             'my_permission(''client''::text, ''write''::text, ''Manager''::text)');
        ELSE
            v_using := replace(r.using_expr, 'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)',
                                             'my_permission(''accounting''::text, ''write''::text, ''Manager''::text)');
            v_check := replace(r.check_expr, 'my_permission(''accounting''::text, ''write''::text, ''Executive''::text)',
                                             'my_permission(''accounting''::text, ''write''::text, ''Manager''::text)');
        END IF;
        v_sql := format('ALTER POLICY %I ON public.%I', r.polname, r.relname);
        IF v_using IS NOT NULL THEN v_sql := v_sql || format(' USING (%s)', v_using); END IF;
        IF v_check IS NOT NULL THEN v_sql := v_sql || format(' WITH CHECK (%s)', v_check); END IF;
        EXECUTE v_sql;
    END LOOP;

    FOR r IN
        SELECT p.oid
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public'
           AND p.prosrc LIKE '%["accounting","write","Executive"]%'
    LOOP
        v_sql := pg_get_functiondef(r.oid);
        v_sql := replace(v_sql, '["accounting","write","Executive"]', '["accounting","write","Manager"]');
        v_sql := replace(v_sql, '-- accounting:write is Executive and above (migration 788);', '-- accounting:write is Manager;');
        EXECUTE v_sql;
    END LOOP;
END $$;
