-- Rollback of migration 824: the thirty-minute window goes; 822's constraints and index come back.
-- A request that is scheduled when this runs goes back to waiting with its confirmation cleared (nothing of the firm was deleted), and
-- a cancelled one that carries a confirmation loses it, so 822's equality holds.

BEGIN;

UPDATE public.platform_purge_requests
   SET status = 'waiting', confirmed_at = NULL, confirmed_by_auth_id = NULL, confirmed_by_email = NULL, erase_after = NULL,
       sign_ins = NULL
 WHERE status = 'scheduled';
UPDATE public.platform_purge_requests
   SET confirmed_at = NULL, confirmed_by_auth_id = NULL, confirmed_by_email = NULL
 WHERE status = 'cancelled' AND confirmed_at IS NOT NULL;

DROP INDEX IF EXISTS public.uq_platform_purge_requests_one_open_per_firm;
CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_purge_requests_one_open_per_firm
    ON public.platform_purge_requests (target_firm_id) WHERE status IN ('waiting', 'running', 'failed');

ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_waits_thirty_minutes;
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_scheduled_says_when;
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_waiting_is_unconfirmed;
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_confirm_is_whole;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_confirm_is_whole
    CHECK ((status IN ('running', 'wiped', 'failed')) = (confirmed_at IS NOT NULL AND confirmed_by_auth_id IS NOT NULL));
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_status_check;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_status_check
    CHECK (status IN ('waiting', 'running', 'cancelled', 'wiped', 'failed'));

ALTER TABLE public.platform_purge_requests DROP COLUMN IF EXISTS sign_ins;
ALTER TABLE public.platform_purge_requests DROP COLUMN IF EXISTS erase_after;

COMMIT;
