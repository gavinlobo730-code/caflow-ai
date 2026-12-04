-- Migration 798: a save sent again with the same key makes no second document (POST-B-279).
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═══════════════════════════════════════════════════════════════════════════
-- A create that reached the server and lost its answer on the way back (a dropped connection, a timeout, a cold start) leaves the
-- screen not knowing whether it went through. The browser no longer sends a write twice by itself (POST-A-412), and the screen tells
-- the person to reload and look first, but a person who presses Save again makes a second receipt, a second supplier payment, a
-- second manual journal or a second invoice: nothing on the server can tell that the second request is the first one again. The
-- posting kernel dedupes only an entry with the same number and date, and a new document has a new number.
--
-- The owner decided on 1-12-2026: the money-document creates accept a key the screen makes, so a retry after an ambiguous failure
-- returns the first answer and makes no second document.
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═══════════════════════════════════════════════════════════════════════════
-- `public.idempotent_requests`, one row per (firm, member, key): the operation it was used for, a fingerprint of what was sent, and
-- once the save is done the answer the server gave. The API claims the row BEFORE it creates anything (the unique key makes a second
-- claim of the same key fail), and the screen's second press then finds it:
--
--   * done, same fingerprint      the stored answer is returned and nothing is created again;
--   * done, another fingerprint   refused: the key was used for something else;
--   * still in progress           refused in words: the first save is still running, or it failed part way and whether it went
--                                 through is not known, so the person looks at the list. It is never run a second time blind.
--
-- A save the server REFUSED before it wrote anything (a 4xx: a wrong figure, a missing field) gives its key back, so the corrected
-- request can be sent with the same key. The table is the API's alone: row security is on with no policy, and the signed-in and
-- anonymous roles hold no privilege on it. A row is kept 48 hours (the API clears older ones of the same member as it claims a new
-- one); nothing reads it after that, and it holds no document, only the answer to a request.
--
-- The member column is guarded like every other (migration 566's `guard_member_firm`): a row cannot name a member of another firm.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.idempotent_requests (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id       UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    user_id       UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    key           TEXT NOT NULL,
    operation     TEXT NOT NULL,
    fingerprint   TEXT NOT NULL,
    state         TEXT NOT NULL DEFAULT 'in_progress',
    status_code   INTEGER,
    response      JSONB,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at  TIMESTAMPTZ,
    CONSTRAINT idempotent_requests_key_shape CHECK (key ~ '^[A-Za-z0-9_-]{8,100}$'),
    CONSTRAINT idempotent_requests_state_check CHECK (state IN ('in_progress', 'done')),
    CONSTRAINT idempotent_requests_done_is_whole
        CHECK ((state = 'done') = (completed_at IS NOT NULL AND status_code IS NOT NULL AND response IS NOT NULL)),
    CONSTRAINT uq_idempotent_requests_firm_member_key UNIQUE (firm_id, user_id, key)
);

CREATE INDEX IF NOT EXISTS idx_idempotent_requests_member_created
    ON public.idempotent_requests (firm_id, user_id, created_at);

COMMENT ON TABLE public.idempotent_requests IS
  'POST-B-279, migration 798. A key a screen sends with a money-document create, claimed before anything is created, so the same '
  'save sent again returns the first answer and makes no second document. The API''s service role alone reads and writes it; a row '
  'is kept 48 hours.';

ALTER TABLE public.idempotent_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.idempotent_requests FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.idempotent_requests TO service_role;

DO $$
DECLARE
    r text;
    verb text;
BEGIN
    PERFORM public.guard_member_firm('public.idempotent_requests');
    FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
        FOREACH verb IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'] LOOP
            IF has_table_privilege(r, 'public.idempotent_requests', verb) THEN
                RAISE EXCEPTION 'migration 798: % still holds % on idempotent_requests', r, verb;
            END IF;
        END LOOP;
    END LOOP;
    IF NOT has_table_privilege('service_role', 'public.idempotent_requests', 'INSERT') THEN
        RAISE EXCEPTION 'migration 798: the API (service_role) cannot write idempotent_requests';
    END IF;
END $$;

COMMIT;
