-- Rollback of migration 941. A sign-in that has already moved stays where it is: the old row then keeps the person's name and no sign-in.
BEGIN;
DROP FUNCTION IF EXISTS public.move_a_removed_members_sign_in(UUID, UUID, UUID);
DROP INDEX IF EXISTS public.idx_users_former_auth_user_id;
ALTER TABLE public.users DROP COLUMN IF EXISTS former_auth_user_id;
COMMIT;
