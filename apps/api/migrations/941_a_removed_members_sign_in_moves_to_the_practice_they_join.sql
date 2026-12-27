-- Migration 941: the sign-in of somebody removed from one practice moves to the practice they join (POST-A-939)
--
-- One sign-in belongs to one practice (`users_auth_user_id_idx`), and a person removed from a team keeps their row and their sign-in on it, because
-- what they did names them (POST-A-924). So somebody who had left one practice could not join another, or start their own, with the address they
-- have always used.
--
-- `former_auth_user_id` is the sign-in a removed person's row held until they joined elsewhere. Their name on what they did is still found by it. No
-- reader that decides who may do anything asks it: every one of them asks `auth_user_id`, which is empty on that row from then on.
--
-- `move_a_removed_members_sign_in` does the whole of it in one transaction: it lets the sign-in go from the old row, writes that in the old practice's
-- own audit log (not where the person went, which is not that practice's to know), and, given an invitation, links it to the invited row and uses the
-- invitation up. A sign-in whose owner was not REMOVED (one only switched off included) is refused, and so is an invitation that is no longer live, with
-- nothing changed. The marks that ended the person's earlier sessions go with the sign-in, so a session from before they were removed opens nothing in
-- the new practice.
--
-- THE SERVER'S ALONE: EXECUTE is the service role's, and the route asks for the person's own verified sign-in and the invitation's own address first.
BEGIN;

ALTER TABLE public.users ADD COLUMN IF NOT EXISTS former_auth_user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL;

COMMENT ON COLUMN public.users.former_auth_user_id IS
  'The sign-in this person used here until they were removed and joined another practice with it. For naming what they did, never for access. '
  'Migration 941, POST-A-939.';

CREATE INDEX IF NOT EXISTS idx_users_former_auth_user_id ON public.users (former_auth_user_id) WHERE former_auth_user_id IS NOT NULL;

CREATE OR REPLACE FUNCTION public.move_a_removed_members_sign_in(p_auth_user_id UUID, p_invite_id UUID DEFAULT NULL, p_firm_id UUID DEFAULT NULL)
RETURNS JSONB
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_old public.users%ROWTYPE;
  v_new public.users%ROWTYPE;
BEGIN
  SELECT * INTO v_old FROM public.users WHERE auth_user_id = p_auth_user_id FOR UPDATE;
  IF NOT FOUND OR v_old.deleted_at IS NULL THEN
    RAISE EXCEPTION 'move_a_removed_members_sign_in: this sign-in is not one a removed member left' USING ERRCODE = 'SI001';
  END IF;

  UPDATE public.users SET auth_user_id = NULL, former_auth_user_id = p_auth_user_id, updated_at = now() WHERE id = v_old.id;
  INSERT INTO public.audit_log (firm_id, actor_id, actor_email, entity_type, entity_id, action, old_data, new_data, metadata)
  VALUES (v_old.firm_id, p_auth_user_id, v_old.email, 'user', v_old.id::text, 'sign_in_unlinked',
          jsonb_build_object('auth_user_id', p_auth_user_id), jsonb_build_object('auth_user_id', NULL),
          jsonb_build_object('source', 'move_a_removed_members_sign_in'));

  IF p_invite_id IS NOT NULL THEN
    UPDATE public.users
       SET auth_user_id = p_auth_user_id, status = 'active', invite_token = NULL, invite_expires_at = NULL,
           former_auth_user_id = NULLIF(former_auth_user_id, p_auth_user_id),
           sessions_revoked_at = v_old.sessions_revoked_at,
           other_sessions_revoked_at = v_old.other_sessions_revoked_at,
           other_sessions_kept_session_id = v_old.other_sessions_kept_session_id,
           updated_at = now()
     WHERE id = p_invite_id AND firm_id = p_firm_id AND auth_user_id IS NULL AND invite_token IS NOT NULL
       AND is_active AND deleted_at IS NULL
    RETURNING * INTO v_new;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'move_a_removed_members_sign_in: the invitation is no longer open' USING ERRCODE = 'SI002';
    END IF;
  END IF;

  RETURN jsonb_build_object('joined', v_new.id, 'sessions_revoked_at', v_old.sessions_revoked_at,
                            'other_sessions_revoked_at', v_old.other_sessions_revoked_at,
                            'other_sessions_kept_session_id', v_old.other_sessions_kept_session_id);
END;
$$;

REVOKE ALL ON FUNCTION public.move_a_removed_members_sign_in(UUID, UUID, UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.move_a_removed_members_sign_in(UUID, UUID, UUID) TO service_role;

COMMIT;
