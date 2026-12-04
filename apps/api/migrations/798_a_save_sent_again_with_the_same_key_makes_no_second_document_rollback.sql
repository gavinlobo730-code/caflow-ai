-- Rollback of migration 798. The table holds only the answers to requests of the last 48 hours, no document, so it is dropped with
-- what it holds; a save sent again after the rollback is simply a new save, as it was before 798.

BEGIN;
SELECT set_config('lock_timeout', '15s', true);
DROP TABLE IF EXISTS public.idempotent_requests;
COMMIT;
