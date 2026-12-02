-- Rollback of migration 789: the three helpers go back to migration 773's bodies (the person's session only, not the firm), and
-- firm_is_open is dropped after nothing calls it.

CREATE OR REPLACE FUNCTION public.get_my_firm_id()
RETURNS uuid
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
  SELECT u.firm_id
    FROM public.users u
   WHERE u.auth_user_id = auth.uid()
     AND public.staff_session_is_live(u.is_active, u.sessions_revoked_at, u.other_sessions_revoked_at, u.other_sessions_kept_session_id)
   LIMIT 1;
$$;

CREATE OR REPLACE FUNCTION public.get_my_role()
RETURNS text
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
  SELECT u.role
    FROM public.users u
   WHERE u.auth_user_id = auth.uid()
     AND public.staff_session_is_live(u.is_active, u.sessions_revoked_at, u.other_sessions_revoked_at, u.other_sessions_kept_session_id)
   LIMIT 1;
$$;

CREATE OR REPLACE FUNCTION public.get_my_user_id()
RETURNS uuid
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
  SELECT u.id
    FROM public.users u
   WHERE u.auth_user_id = auth.uid()
     AND public.staff_session_is_live(u.is_active, u.sessions_revoked_at, u.other_sessions_revoked_at, u.other_sessions_kept_session_id)
   LIMIT 1;
$$;

DROP FUNCTION IF EXISTS public.firm_is_open(uuid);
