-- Rollback of migration 822: the stepped purge goes; migration 792's constraints and index come back.
-- A request that is running or part-done when this runs is set to failed first, so 792's constraints hold.

BEGIN;

DROP FUNCTION IF EXISTS public.platform_purge_firm_step(uuid, int);
DROP TABLE IF EXISTS public.platform_purge_broken;
DROP TABLE IF EXISTS public.platform_purge_steps;

UPDATE public.platform_purge_requests SET status = 'failed' WHERE status = 'running';

DROP INDEX IF EXISTS public.uq_platform_purge_requests_one_open_per_firm;
CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_purge_requests_one_waiting_per_firm
    ON public.platform_purge_requests (target_firm_id) WHERE status = 'waiting';

ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_confirm_is_whole;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_confirm_is_whole
    CHECK ((status IN ('wiped', 'failed')) = (confirmed_at IS NOT NULL AND confirmed_by_auth_id IS NOT NULL));
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_status_check;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_status_check
    CHECK (status IN ('waiting', 'cancelled', 'wiped', 'failed'));

ALTER TABLE public.platform_purge_requests
    DROP COLUMN IF EXISTS files,
    DROP COLUMN IF EXISTS client_ids,
    DROP COLUMN IF EXISTS failure,
    DROP COLUMN IF EXISTS last_step_at,
    DROP COLUMN IF EXISTS progress;

COMMIT;
