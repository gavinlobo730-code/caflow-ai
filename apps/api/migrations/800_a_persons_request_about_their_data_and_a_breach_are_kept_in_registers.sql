-- Migration 800: a person's request about their data, and a breach of personal data, are kept in two registers (POST-B-009).
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THE OWNER DECIDED
-- ═══════════════════════════════════════════════════════════════════════════
-- On 1-12-2026 the owner decided to build the data-protection pack: a register of people's requests (access, correction, erasure)
-- with their dates, a breach register, and a processing-record export. What a statutory clock says (the days to answer a request,
-- the hours to report a breach) is NOT built here: the DPDP Rules 2025 were not read from their text, and the owner's list (S2)
-- keeps every statutory clock, deadline and purge out of these registers until counsel supplies it. So every date below is a date the
-- firm records, and the product computes none.
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═══════════════════════════════════════════════════════════════════════════
-- 1. `public.data_principal_requests`: one row per request a person makes about their data, to the firm or about a client's records:
--    the kind (access, correction, erasure, a grievance, consent withdrawn, a nomination), who asked and how to reach them, what it
--    is about, the day it was received, the day the firm means to answer by (the firm's own date), and how it ended (answered,
--    refused or withdrawn, with the outcome in words and the day). An open request has no outcome and no closing day; a closed one has
--    both, and a refusal or an answer says what it was.
-- 2. `public.personal_data_breaches`: one row per breach: when it was discovered, what happened, what data and how many people
--    were affected (an estimate, or unknown), and when the firm told the Data Protection Board, the people affected and CERT-In (each
--    a moment the firm records; none is required here). Open or closed, with notes.
-- Both: the client is optional (a request or a breach may be about the firm's own records), and a row names a client and members
-- of its own firm (`guard_client_firm`, `guard_member_firm`). Who recorded and who last changed a row are kept on the row, because
-- these tables carry no change-log trigger: that trigger copies the whole row into the audit log, and the row holds a requester's
-- name and contact.
--
-- SECURITY, the shape of migration 799: row security on, nothing granted to the signed-in or anonymous roles (the API reads and
-- writes with its privileged client, asking the firm's own `admin` permission), the service role's usual four privileges, and the
-- policies every client table carries as the second lock, the three rules of a member made read-only on a client among them.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.data_principal_requests (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id            UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id          UUID REFERENCES public.clients(id) ON DELETE CASCADE,
    kind               TEXT NOT NULL,
    requester_name     TEXT NOT NULL,
    requester_contact  TEXT,
    about              TEXT NOT NULL,
    received_on        DATE NOT NULL,
    respond_by         DATE,
    status             TEXT NOT NULL DEFAULT 'open',
    outcome            TEXT,
    closed_on          DATE,
    created_by         UUID REFERENCES public.users(id) ON DELETE SET NULL,
    updated_by         UUID REFERENCES public.users(id) ON DELETE SET NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT data_principal_requests_kind_check
        CHECK (kind IN ('access', 'correction', 'erasure', 'grievance', 'consent_withdrawn', 'nomination')),
    CONSTRAINT data_principal_requests_status_check CHECK (status IN ('open', 'answered', 'refused', 'withdrawn')),
    CONSTRAINT data_principal_requests_requester_said CHECK (length(btrim(requester_name)) BETWEEN 1 AND 200),
    CONSTRAINT data_principal_requests_contact_size CHECK (requester_contact IS NULL OR length(requester_contact) <= 200),
    CONSTRAINT data_principal_requests_about_said CHECK (length(btrim(about)) BETWEEN 1 AND 2000),
    CONSTRAINT data_principal_requests_outcome_size CHECK (outcome IS NULL OR length(outcome) <= 2000),
    CONSTRAINT data_principal_requests_respond_by_after_receipt CHECK (respond_by IS NULL OR respond_by >= received_on),
    CONSTRAINT data_principal_requests_closed_after_receipt CHECK (closed_on IS NULL OR closed_on >= received_on),
    -- Open means no outcome and no closing day; closed means a closing day, and an answer or a refusal says what it was.
    -- (A status the register does not know is the status check's to refuse, so it is not refused here a second time.)
    CONSTRAINT data_principal_requests_closed_is_whole CHECK (
        status NOT IN ('open', 'answered', 'refused', 'withdrawn')
        OR (status = 'open' AND closed_on IS NULL AND outcome IS NULL)
        OR (status = 'withdrawn' AND closed_on IS NOT NULL)
        OR (status IN ('answered', 'refused') AND closed_on IS NOT NULL AND length(btrim(coalesce(outcome, ''))) > 0))
);

CREATE INDEX IF NOT EXISTS idx_data_principal_requests_firm
    ON public.data_principal_requests (firm_id, received_on DESC, id);
CREATE INDEX IF NOT EXISTS idx_data_principal_requests_client
    ON public.data_principal_requests (client_id) WHERE client_id IS NOT NULL;

COMMENT ON TABLE public.data_principal_requests IS
  'POST-B-009, migration 800. A request a person makes about their data (access, correction, erasure, a grievance, consent '
  'withdrawn, a nomination): who, what, received when, the firm''s own date to answer by, and how it ended. The product computes no '
  'statutory deadline (owner''s list S2).';

CREATE TABLE IF NOT EXISTS public.personal_data_breaches (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id              UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id            UUID REFERENCES public.clients(id) ON DELETE CASCADE,
    discovered_at        TIMESTAMPTZ NOT NULL,
    what_happened        TEXT NOT NULL,
    data_affected        TEXT,
    people_affected      INTEGER,
    board_intimated_at   TIMESTAMPTZ,
    people_intimated_at  TIMESTAMPTZ,
    certin_reported_at   TIMESTAMPTZ,
    status               TEXT NOT NULL DEFAULT 'open',
    closed_on            DATE,
    notes                TEXT,
    created_by           UUID REFERENCES public.users(id) ON DELETE SET NULL,
    updated_by           UUID REFERENCES public.users(id) ON DELETE SET NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT personal_data_breaches_status_check CHECK (status IN ('open', 'closed')),
    CONSTRAINT personal_data_breaches_what_said CHECK (length(btrim(what_happened)) BETWEEN 1 AND 4000),
    CONSTRAINT personal_data_breaches_data_size CHECK (data_affected IS NULL OR length(data_affected) <= 2000),
    CONSTRAINT personal_data_breaches_notes_size CHECK (notes IS NULL OR length(notes) <= 4000),
    CONSTRAINT personal_data_breaches_people_counted CHECK (people_affected IS NULL OR people_affected >= 0),
    CONSTRAINT personal_data_breaches_told_after_discovery CHECK (
        (board_intimated_at IS NULL OR board_intimated_at >= discovered_at)
        AND (people_intimated_at IS NULL OR people_intimated_at >= discovered_at)
        AND (certin_reported_at IS NULL OR certin_reported_at >= discovered_at)),
    CONSTRAINT personal_data_breaches_closed_is_whole CHECK ((status = 'open') = (closed_on IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_personal_data_breaches_firm
    ON public.personal_data_breaches (firm_id, discovered_at DESC, id);
CREATE INDEX IF NOT EXISTS idx_personal_data_breaches_client
    ON public.personal_data_breaches (client_id) WHERE client_id IS NOT NULL;

COMMENT ON TABLE public.personal_data_breaches IS
  'POST-B-009, migration 800. A breach of personal data: when it was discovered, what happened, what and whom it affected, and when '
  'the firm told the Data Protection Board, the people affected and CERT-In. Every moment is one the firm records; the product '
  'computes no statutory deadline (owner''s list S2).';

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['data_principal_requests', 'personal_data_breaches'] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC, anon, authenticated', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO service_role', t);

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_firm_isolation', t);
        EXECUTE format('CREATE POLICY %I ON public.%I FOR ALL TO authenticated '
                       'USING (firm_id = (SELECT public.get_my_firm_id())) WITH CHECK (firm_id = (SELECT public.get_my_firm_id()))',
                       t || '_firm_isolation', t);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_assignment_scope', t);
        EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                       'USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                       'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false)) '
                       'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                       'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))',
                       t || '_assignment_scope', t);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_internal_partner_only', t);
        EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                       'USING ((SELECT public.get_my_role()) = ''Partner''::text '
                       'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text) '
                       'WITH CHECK ((SELECT public.get_my_role()) = ''Partner''::text '
                       'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)',
                       t || '_internal_partner_only', t);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_insert', t);
        EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK '
                       '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                       t || '_ro_insert', t);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_update', t);
        EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR UPDATE TO authenticated USING '
                       '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false)) '
                       'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                       t || '_ro_update', t);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_delete', t);
        EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR DELETE TO authenticated USING '
                       '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                       t || '_ro_delete', t);

        PERFORM public.guard_client_firm(format('public.%I', t)::regclass);
        PERFORM public.guard_member_firm(format('public.%I', t)::regclass);

        IF has_table_privilege('authenticated', format('public.%I', t), 'SELECT, INSERT, UPDATE, DELETE')
           OR has_table_privilege('anon', format('public.%I', t), 'SELECT, INSERT, UPDATE, DELETE') THEN
            RAISE EXCEPTION 'migration 800: a signed-in or anonymous role still reaches %', t;
        END IF;
    END LOOP;
END $$;

-- The policies above are made in a loop, so their names are declared here for the guard that compares the migrations with production
-- (`tests/test_guards_match_production_pg.py`), which treats a policy a newer migration creates as on its way:
-- guards in flight: policies named like ^(data_principal_requests|personal_data_breaches)_

COMMIT;
