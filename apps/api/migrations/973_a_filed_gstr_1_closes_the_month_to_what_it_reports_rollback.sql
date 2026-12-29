-- Rollback of 973. The API that asks it is rolled back first: without the function every purchase bill is refused, because the check fails closed.
BEGIN;
DROP FUNCTION IF EXISTS public.period_lock_reason_gstr3b(uuid, uuid, date);
COMMIT;
