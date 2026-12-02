-- Migration 789: a suspended or soft-deleted FIRM is nobody to the database, as it already is to the API (ledger POST-B-011).
--
-- WHAT WAS WRONG
-- core/auth.py refuses every member of a firm the platform administrator suspended ("Firm suspended", firms.is_active = false) or
-- soft-deleted ("Firm unavailable", firms.deleted_at set). The database did not ask the firm at all: get_my_firm_id, get_my_role
-- and get_my_user_id, the three helpers every row-security policy asks, judge the PERSON (users.is_active and the session marks,
-- public.staff_session_is_live, migrations 468, 767 and 773) and never the firm. A suspension also stamps every member's
-- sessions_revoked_at, so a session open at the time is already refused; what was left is a member who signs in AGAIN while the
-- firm is suspended or deleted: the API refuses them, and a request made straight to the database over PostgREST with the same
-- token still read every row a signed-in session can reach there. Decided by the owner on 1-12-2026: the database refuses a
-- suspended or soft-deleted firm too, by extending the check the three helpers make.
--
-- WHAT THIS DOES
-- * public.firm_is_open(firm) is the firm's half of the question, written once, the SQL twin of core/auth.py's two refusals: the
--   firm exists, is not explicitly is_active = false (NULL is open, as the API reads it) and has no deleted_at. Always TRUE or
--   FALSE, never NULL. An ordinary (SECURITY INVOKER) function with a fixed search path, executable by the service role alone: the
--   three helpers that ask it are SECURITY DEFINER, so inside them it runs as their owner and reads `firms`; nobody signed in may
--   call it directly, so it cannot be used to ask whether some other firm is open (and the rule that a definer function with an
--   argument a signed-in user can call must ask who is calling does not arise).
-- * The three helpers ask it beside staff_session_is_live. Their bodies are migration 773's (the last migration that defines each,
--   found by number), with the one condition added; owner, grants and comments are untouched (CREATE OR REPLACE), and so is every
--   policy, because they ask these three.
--
-- WHAT IT DOES NOT DO. It does not touch the portal principals (a client-portal user or a portal employee has no `users` row and is
-- judged by functions of their own), the service role (the API's privileged client and the platform administrator's routes use
-- it, so a suspension can still be undone), or a firm's data.
--
-- Functions only. Reversible: 789_..._rollback.sql restores 773's three bodies and drops firm_is_open. Applied with the API already
-- deployed: the API does not call these functions.

CREATE OR REPLACE FUNCTION public.firm_is_open(p_firm uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SET search_path = public, pg_catalog
AS $$
  SELECT COALESCE((
    SELECT COALESCE(f.is_active, TRUE) AND f.deleted_at IS NULL
      FROM public.firms f
     WHERE f.id = p_firm
  ), FALSE)
$$;

REVOKE ALL ON FUNCTION public.firm_is_open(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.firm_is_open(uuid) TO service_role;

COMMENT ON FUNCTION public.firm_is_open(uuid) IS
  'Is this firm open? The SQL twin of core/auth.py''s two firm refusals: the firm exists, is not is_active = false, and has no '
  'deleted_at. Always TRUE or FALSE. Asked by get_my_firm_id, get_my_role and get_my_user_id beside staff_session_is_live. '
  'Migration 789 (POST-B-011).';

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
     AND public.firm_is_open(u.firm_id)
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
     AND public.firm_is_open(u.firm_id)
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
     AND public.firm_is_open(u.firm_id)
   LIMIT 1;
$$;
