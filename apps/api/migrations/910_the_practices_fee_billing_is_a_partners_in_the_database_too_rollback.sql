-- Rollback of migration 910: `my_permission` as migration 530 left it (a stored grant on `practice` or `billing` counts again), and the
-- write verbs production held on `billing_schedules` for `authenticated` (INSERT, UPDATE, DELETE; the row policy still asks for a Partner).
-- TRUNCATE is not given back: a platform default PostgREST does not expose. The API's own writes work either side.

CREATE OR REPLACE FUNCTION public.my_permission(
  resource      text,
  action        text,
  minimum_role  text
)
RETURNS boolean
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
DECLARE
  v_granted boolean;
BEGIN
  -- The person's own answer, if they have one. `granted` is NOT NULL and the
  -- ROW is what is optional, so "no opinion" has exactly one spelling and a
  -- NULL here means only that no row was found — which is also what a member
  -- who is no longer live gets, because get_my_user_id() is NULL for them.
  -- A row counts only if it was written in the member's own firm (530).
  SELECT up.granted
    INTO v_granted
    FROM public.user_permissions up
   WHERE up.user_id = public.get_my_user_id()
     AND up.firm_id = public.get_my_firm_id()
     AND up.resource = my_permission.resource
     AND up.action   = my_permission.action
   LIMIT 1;

  IF v_granted IS NULL THEN
    -- No row: the role decides, at the minimum this policy names.
    RETURN public.my_role_at_least(minimum_role);
  END IF;

  IF v_granted IS FALSE
     AND public.role_rank(public.get_my_role()) >= public.role_rank('Partner')
     AND (my_permission.resource, my_permission.action) IN
         (('team','read'), ('team','write'), ('firm','read'), ('firm','admin'))
  THEN
    -- A Partner keeps the four pairs that reach the access screen itself,
    -- whatever the grid says. See migration 415's header.
    RETURN true;
  END IF;

  RETURN v_granted;
END;
$$;

GRANT INSERT, UPDATE, DELETE ON public.billing_schedules TO authenticated;
