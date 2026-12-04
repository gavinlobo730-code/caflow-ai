-- Rollback of migration 797. It REFUSES while any assignment is read-only: dropping the column would quietly hand that member full
-- access to the client again, which is a decision a Partner made and only a Partner can undo (set the assignment back to full first).

SELECT set_config('lock_timeout', '15s', true);

DO $$
DECLARE
    r record;
    n int;
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'user_client_assignments' AND column_name = 'access') THEN
        EXECUTE 'SELECT count(*) FROM public.user_client_assignments WHERE access = ''read_only''' INTO n;
        IF n > 0 THEN
            RAISE EXCEPTION 'rollback of 797 refused: % assignment(s) are read-only; set them back to full first', n;
        END IF;
    END IF;

    FOR r IN
        SELECT c.relname AS tbl, p.polname
          FROM pg_policy p
          JOIN pg_class c ON c.oid = p.polrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND p.polname ~ '_ro_(insert|update|delete)$'
           AND EXISTS (SELECT 1 FROM pg_policy q WHERE q.polrelid = p.polrelid AND q.polname LIKE '%\_assignment\_scope')
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', r.polname, r.tbl);
    END LOOP;
END $$;

DROP FUNCTION IF EXISTS public.my_read_only_client_ids();
ALTER TABLE public.user_client_assignments DROP CONSTRAINT IF EXISTS user_client_assignments_access_check;
ALTER TABLE public.user_client_assignments DROP COLUMN IF EXISTS access;
