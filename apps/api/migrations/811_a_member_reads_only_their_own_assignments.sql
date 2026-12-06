-- Migration 811: a member reads only their own client assignments, and whoever may change assignments reads the firm's (POST-B-041).
--
-- WHAT WAS OPEN
--   `firm_members_see_assignments` (migration 022, left as it was by 478) let every signed-in member read every row of
--   `public.user_client_assignments` in their firm. The browser holds SELECT on the table, so an Executive or a Reviewer could
--   list, over PostgREST, which colleague is assigned to which client: who looks after whom, across the whole firm, for
--   people the firm gave a few clients each. Migration 478 closed the WRITES and left this READ firm-wide because the API was
--   then thought to read the caller's own rows under the caller's sign-in.
--
-- WHAT WAS CHECKED FIRST (the owner's condition, 1-12-2026: narrow it "after confirming every other reader of the table runs
--   as the server or a Partner"), against the code and against production on 6-12-2026 (IST), read-only:
--   * the database: the four functions that read the table run as their owner (`can_access_client`, `my_assigned_client_ids`,
--     `my_read_only_client_ids`) or are the server's alone (`team_performance`); the two other policies that read it
--     (`client_instructions_assignment`, `knowledge_articles_assignment`) read the caller's own rows only;
--   * the API: `core/authz` and `services/practice_mail_service` read it with the privileged client; the assignments router's
--     three reads, which ran as the caller, move to the privileged client in the same change, behind the route's own
--     `rbac("assignment", "read")` and the firm;
--   * the browser: no screen reads the table.
--
-- WHAT THIS DOES
--   Replaces the SELECT policy with one that admits a row of the caller's firm when it is the caller's own, or when the caller
--   may change assignments (`my_permission('assignment', 'write', 'Partner')`, the same question the three write policies of
--   478 ask, so a Partner reads every row by default and a member the access grid gave the write also reads what they change;
--   a write's RETURNING needs the read). A suspended or signed-out member is nobody (`get_my_user_id`, `get_my_firm_id`
--   answer NULL, migration 468). Each helper is an uncorrelated sub-select, asked once per statement (migration 525's rule).
--
-- Idempotent. Reversible: 811_..._rollback.sql puts the firm-wide read back.

SELECT set_config('lock_timeout', '15s', true);

DROP POLICY IF EXISTS "firm_members_see_assignments" ON public.user_client_assignments;
DROP POLICY IF EXISTS "members_see_own_assignments" ON public.user_client_assignments;
CREATE POLICY "members_see_own_assignments" ON public.user_client_assignments
  FOR SELECT TO authenticated
  USING (
    firm_id = (SELECT public.get_my_firm_id())
    AND (
      user_id = (SELECT public.get_my_user_id())
      OR (SELECT public.my_permission('assignment', 'write', 'Partner'))
    )
  );

COMMENT ON POLICY "members_see_own_assignments" ON public.user_client_assignments IS
  'POST-B-041 (migration 811): a member reads their own assignments; whoever may change assignments (a Partner by default) reads the firm''s.';
