-- Rollback for migration 811: the firm-wide read of migration 022 comes back, in the once-per-statement shape migration 525 gave it.
--
-- Rolling back lets every signed-in member of a firm list, over PostgREST, which colleague is assigned to which client.

DROP POLICY IF EXISTS "members_see_own_assignments" ON public.user_client_assignments;
DROP POLICY IF EXISTS "firm_members_see_assignments" ON public.user_client_assignments;
CREATE POLICY "firm_members_see_assignments" ON public.user_client_assignments
  FOR SELECT TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()));
