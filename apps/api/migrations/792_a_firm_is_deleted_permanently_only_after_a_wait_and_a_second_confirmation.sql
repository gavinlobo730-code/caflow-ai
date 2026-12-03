-- Migration 792: a firm is permanently deleted only after a 24-hour wait, and only when a platform administrator confirms it again
-- (POST-B-350, the owner's decisions of 30 November and 3 December 2026).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- `DELETE /api/platform/firms/{id}/permanent` wiped a firm and everything in it the moment it was called. The server asked for a
-- fresh authenticator code (POST-A-484); the typed firm name was checked by the page alone, and there was no wait and no way back.
-- The owner decided: the server checks a fresh code AND the typed firm name, the request then waits 24 hours and can be cancelled,
-- and when the 24 hours are up nothing is wiped by itself: an administrator confirms once more (with a fresh code and the name again),
-- and only that confirmation wipes. Once a second platform administrator exists, the one who confirms is not the one who asked.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
--   `platform_purge_requests`: one row per request to delete a firm permanently. Who asked and when, the moment the wait ends
--   (`wipe_after`, 24 hours after the request: a CHECK holds it), who cancelled it or confirmed it and when, and how it ended. At most
--   one request waits for a firm at a time (a partial unique index).
--
--   THE TARGET IS `target_firm_id` AND NOT `firm_id`, ON PURPOSE (the reason `platform_audit` gives in migration 089):
--   `platform_purge_firm` deletes every row of every table that carries a `firm_id` column, and this record must survive the purge it
--   records. It carries the firm's name for the same reason: the firm row is gone afterwards. No foreign key to `firms` either, for
--   the same reason.
--
-- SECURITY: row security on with no policy, and every privilege revoked from PUBLIC, anon and the signed-in role; the API's
-- service role alone reads and writes it, for a person `require_platform_admin_mfa` has already judged (the shape of
-- `platform_audit`, migrations 089 and 091).
--
-- DEPLOY ORDER: nothing reads the table until the code that ships after this; the API works as before when it applies.
--
-- Idempotent. Reversible: 792_..._rollback.sql drops the table (the record of requests is lost).

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.platform_purge_requests (
    id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    target_firm_id         UUID NOT NULL,
    firm_name              TEXT NOT NULL,
    requested_by_auth_id   UUID NOT NULL,
    requested_by_email     TEXT,
    requested_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    wipe_after             TIMESTAMPTZ NOT NULL,
    status                 TEXT NOT NULL DEFAULT 'waiting',
    cancelled_by_auth_id   UUID,
    cancelled_by_email     TEXT,
    cancelled_at           TIMESTAMPTZ,
    confirmed_by_auth_id   UUID,
    confirmed_by_email     TEXT,
    confirmed_at           TIMESTAMPTZ,
    outcome                JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT platform_purge_requests_status_check
        CHECK (status IN ('waiting', 'cancelled', 'wiped', 'failed')),
    CONSTRAINT platform_purge_requests_waits_a_day
        CHECK (wipe_after >= requested_at + interval '24 hours'),
    CONSTRAINT platform_purge_requests_cancel_is_whole
        CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL AND cancelled_by_auth_id IS NOT NULL)),
    CONSTRAINT platform_purge_requests_confirm_is_whole
        CHECK ((status IN ('wiped', 'failed')) = (confirmed_at IS NOT NULL AND confirmed_by_auth_id IS NOT NULL)),
    CONSTRAINT platform_purge_requests_confirmed_after_the_wait
        CHECK (confirmed_at IS NULL OR confirmed_at >= wipe_after)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_purge_requests_one_waiting_per_firm
    ON public.platform_purge_requests (target_firm_id) WHERE status = 'waiting';

COMMENT ON TABLE public.platform_purge_requests IS
  'POST-B-350, migration 792. A request to delete a firm permanently: it waits 24 hours, may be cancelled, and is carried out only '
  'when a platform administrator confirms it again after the wait. target_firm_id, not firm_id, so platform_purge_firm does not '
  'sweep away the record of the purge it carries out. The API''s service role alone reads and writes it.';

ALTER TABLE public.platform_purge_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.platform_purge_requests FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.platform_purge_requests TO service_role;

-- ── what must hold ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
DO $$
DECLARE
    r text;
    verb text;
BEGIN
    FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
        FOREACH verb IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'] LOOP
            IF has_table_privilege(r, 'public.platform_purge_requests', verb) THEN
                RAISE EXCEPTION 'migration 792: % still holds % on platform_purge_requests', r, verb;
            END IF;
        END LOOP;
    END LOOP;
    IF NOT has_table_privilege('service_role', 'public.platform_purge_requests', 'INSERT') THEN
        RAISE EXCEPTION 'migration 792: the API (service_role) cannot write platform_purge_requests';
    END IF;
    -- The record must outlive the purge it records: platform_purge_firm deletes from every table with a firm_id column.
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = 'public' AND table_name = 'platform_purge_requests' AND column_name = 'firm_id') THEN
        RAISE EXCEPTION 'migration 792: platform_purge_requests carries a firm_id column, which the purge would sweep';
    END IF;
END $$;

COMMIT;
