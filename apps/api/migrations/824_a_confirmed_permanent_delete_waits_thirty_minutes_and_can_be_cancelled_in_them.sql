-- Migration 824: a confirmed permanent delete waits thirty minutes and can be cancelled in them (POST-A-701).
--
-- WHAT WAS WRONG
--   The owner's design of 9-12-2026 (IST): after the 24-hour wait and the administrator's second confirmation, the firm's people are
--   told by mail that the firm is erased in thirty minutes, the delete waits those thirty minutes and can be cancelled in them, and only
--   then runs. Until now a confirmation claimed the request (`running`) and the delete began at once, so there was no state in which a
--   confirmed delete could still be stopped.
--
-- WHAT THIS DOES
--   * a request may be `scheduled`: confirmed, with `erase_after` (thirty minutes after the confirmation or later, which a CHECK holds),
--     and not yet begun. The API begins it (`running`) once `erase_after` has passed and the request is still `scheduled`;
--   * a `scheduled` request may be cancelled: the confirmation stays on the record beside the cancel, so the two "whole" checks become an
--     implication each way rather than an equality (a cancelled request may carry a confirmation; a waiting one never does);
--   * one open request a firm at a time counts a `scheduled` one;
--   * `sign_ins` holds the firm's sign-ins (account, address, kind, name) from the moment the delete begins until it is done, so a delete
--     carried on after a restart still tells them and still removes their accounts; it is cleared once that is done.
--
-- Idempotent. Reversible: the rollback returns a scheduled request to waiting with its confirmation cleared, and restores 822's
-- constraints and index.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.platform_purge_requests ADD COLUMN IF NOT EXISTS erase_after TIMESTAMPTZ;
-- The sign-ins of the firm, read when the delete begins (its rows are gone once it has run): who is told when it is done and whose
-- account is removed. Cleared when the delete is done, so the record of a purge keeps no address of the people it removed.
ALTER TABLE public.platform_purge_requests ADD COLUMN IF NOT EXISTS sign_ins JSONB;

ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_status_check;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_status_check
    CHECK (status IN ('waiting', 'scheduled', 'running', 'cancelled', 'wiped', 'failed'));

-- A request that has been confirmed (scheduled, running, wiped or failed) names who confirmed it and when; a waiting one does not (a
-- confirmation that is given back clears it); a cancelled one may carry one (cancelled in its thirty minutes) or not (cancelled while
-- it waited).
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_confirm_is_whole;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_confirm_is_whole
    CHECK (status NOT IN ('scheduled', 'running', 'wiped', 'failed') OR (confirmed_at IS NOT NULL AND confirmed_by_auth_id IS NOT NULL));
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_waiting_is_unconfirmed;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_waiting_is_unconfirmed
    CHECK (status <> 'waiting' OR (confirmed_at IS NULL AND confirmed_by_auth_id IS NULL));

-- A scheduled request says when it will be erased, and that is at least thirty minutes after its confirmation.
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_scheduled_says_when;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_scheduled_says_when
    CHECK (status <> 'scheduled' OR erase_after IS NOT NULL);
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_waits_thirty_minutes;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_waits_thirty_minutes
    CHECK (erase_after IS NULL OR (confirmed_at IS NOT NULL AND erase_after >= confirmed_at + interval '30 minutes'));

DROP INDEX IF EXISTS public.uq_platform_purge_requests_one_open_per_firm;
CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_purge_requests_one_open_per_firm
    ON public.platform_purge_requests (target_firm_id) WHERE status IN ('waiting', 'scheduled', 'running', 'failed');

COMMIT;
