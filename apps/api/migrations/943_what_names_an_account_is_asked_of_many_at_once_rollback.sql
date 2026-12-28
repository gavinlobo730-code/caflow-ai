-- Rollback of migration 943. The API's undo of a Tally import then answers that it could not ask, and changes nothing.
DROP FUNCTION IF EXISTS public.accounts_named_elsewhere(uuid, uuid[]);
