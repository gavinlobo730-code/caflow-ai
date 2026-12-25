-- Migration 910: the practice's fee billing is a Partner's in the database too (ledger POST-A-879, part 2 of 2).
--
-- WHAT WAS WRONG
--   The owner decided on 21-11-2026 that the practice's own records and its fee billing are a Partner's by the role, whatever the Team
--   screen's grid says. The API's resolver, the Team screen and the access-request door read one list since part 1
--   (`core/permission_words.PARTNERS_ALONE`). The database did not:
--   1. `public.my_permission`, which the row policies ask, still honoured a stored GRANT on `practice` or `billing`. The write door refuses
--      one and none is stored, so this is the backstop for a row that reached the table another way (a restored backup, a hand-run UPDATE).
--   2. `billing_schedules` (what each client is billed, how often and from when) still gave the signed-in role INSERT, UPDATE and DELETE.
--      The browser writes it nowhere, and the API's three writers use the server's own client since part 1.
--
-- WHAT THIS DOES
--   1. Restates `my_permission` from migration 530, the last to define it, with ONE branch added: a grant on those two resources is answered
--      by the role, exactly as if there were no row. A BLOCK is still honoured, so a Partner can still be taken off billing.
--   2. REVOKES INSERT, UPDATE, DELETE and TRUNCATE on `billing_schedules` from `authenticated`, `anon` and PUBLIC, then checks the EFFECTIVE
--      privilege and that `service_role` kept its writes, as migration 906 did. Reading and the row policies are untouched.
--
-- DEPLOY ORDER. Part 1 must be LIVE first: with `USE_USER_JWT` on, a writer still on the caller's own client is refused the moment the
-- grant goes. `tests/test_the_practices_own_billing_is_a_partners_and_no_tick_opens_it.py` holds part 1.
--
-- Idempotent. Reversible: the rollback restores 530's function and the three verbs production held.

SELECT set_config('lock_timeout', '15s', true);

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

  IF v_granted IS TRUE AND my_permission.resource IN ('practice', 'billing') THEN
    -- The practice's own records and its fee billing are a Partner's by the role, and no tick opens them (910). The write door refuses such
    -- a grant, so a row that says it came another way and is answered as if it were not there. A block still counts, below.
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

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.billing_schedules FROM PUBLIC, authenticated, anon;

DO $$
DECLARE
    r text;
    verb text;
BEGIN
    FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
        FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
            IF has_table_privilege(r, 'public.billing_schedules', verb) THEN
                RAISE EXCEPTION 'migration 910: % still holds % on billing_schedules', r, verb;
            END IF;
        END LOOP;
        IF has_any_column_privilege(r, 'public.billing_schedules', 'INSERT')
           OR has_any_column_privilege(r, 'public.billing_schedules', 'UPDATE') THEN
            RAISE EXCEPTION 'migration 910: % still holds a column-level write privilege on billing_schedules', r;
        END IF;
    END LOOP;
    IF NOT has_table_privilege('service_role', 'public.billing_schedules', 'INSERT')
       OR NOT has_table_privilege('service_role', 'public.billing_schedules', 'UPDATE')
       OR NOT has_table_privilege('service_role', 'public.billing_schedules', 'DELETE') THEN
        RAISE EXCEPTION 'migration 910: service_role lost its write on billing_schedules';
    END IF;
END $$;
