-- Rollback of migration 915. The recorded share counts go.
BEGIN;
SELECT set_config('lock_timeout', '15s', true);
DROP TABLE IF EXISTS public.client_equity_shares;
COMMIT;
