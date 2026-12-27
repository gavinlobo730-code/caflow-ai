-- Migration 931: who signs a client's TDS statements is recorded once (POST-B-132).
--
-- WHAT WAS MISSING
--   The government's TDS statement file names the person responsible for deducting tax: their name, designation, PAN, address, State, pincode, email and
--   mobile number, every field compulsory. Nothing recorded any of it, so no such file could be built.
--
-- WHAT THIS DOES
--   One row a client, made by a person: who that is, and what kind of deductor the client is where the client's own legal form does not say (a society has
--   no one entry in the format's list). It is used to build the file and for nothing else; a statement already prepared keeps what it was prepared with.
--
-- WHO MAY TOUCH IT: the API alone, naming the firm and the client it has asserted. Nobody signed in holds a privilege; the row policies are the second lock.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.client_tds_signatories (
    id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id            UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
    client_id          UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    name               TEXT        NOT NULL,
    designation        TEXT        NOT NULL,
    pan                TEXT        NOT NULL,
    address            TEXT        NOT NULL,
    city               TEXT        NOT NULL,
    state              TEXT        NOT NULL,
    pincode            TEXT        NOT NULL,
    email              TEXT        NOT NULL,
    mobile             TEXT        NOT NULL,
    deductor_category  TEXT,
    updated_by         UUID        REFERENCES public.users(id) ON DELETE SET NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT client_tds_signatories_name_check CHECK (char_length(btrim(name)) BETWEEN 1 AND 75),
    CONSTRAINT client_tds_signatories_designation_check CHECK (char_length(btrim(designation)) BETWEEN 1 AND 20),
    CONSTRAINT client_tds_signatories_pan_check CHECK (pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'),
    CONSTRAINT client_tds_signatories_pincode_check CHECK (pincode ~ '^[1-9][0-9]{5}$'),
    CONSTRAINT client_tds_signatories_mobile_check CHECK (mobile ~ '^[0-9]{10}$'),
    CONSTRAINT client_tds_signatories_category_check
        CHECK (deductor_category IS NULL OR deductor_category IN ('K', 'M', 'P', 'T', 'J', 'B', 'Q', 'F')),
    CONSTRAINT client_tds_signatories_one_a_client UNIQUE (firm_id, client_id)
);

COMMENT ON TABLE public.client_tds_signatories IS
    'POST-B-132, migration 931. The person responsible for deducting a client''s tax, as the TDS statement file names them. Written by the API only.';

-- The database refuses a row whose client, or whose editor, is another firm's.
SELECT public.guard_client_firm('public.client_tds_signatories');
SELECT public.guard_member_firm('public.client_tds_signatories');

DROP TRIGGER IF EXISTS trg_audit_capture ON public.client_tds_signatories;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.client_tds_signatories
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.client_tds_signatories ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.client_tds_signatories FROM PUBLIC;
REVOKE ALL ON public.client_tds_signatories FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_tds_signatories TO service_role;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['client_tds_signatories'] LOOP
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
    END LOOP;
END $$;

COMMIT;
