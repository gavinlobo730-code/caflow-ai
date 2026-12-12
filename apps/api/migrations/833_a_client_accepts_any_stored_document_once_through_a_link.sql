-- POST-A-202 (first slice): a client accepts a stored document (a representation letter, an authorisation, a declaration) from a
-- link, without an account, as an engagement letter is signed. One row per request: the document, who it is for, until when the link
-- works, the hash of the link's token (never the token), the fingerprint of the document's bytes when the link was made (an accepted
-- copy is of exactly those bytes), and the acceptance evidence. The signed copy (the document plus an audit page) is stored in the
-- client's own folder. It is click-to-accept consent, not an Aadhaar eSign or a digital signature certificate, and the page says so.
-- A signed-in session reaches nothing here (no grant, row security on with no policy). One transaction, as every migration is.

CREATE TABLE IF NOT EXISTS public.document_acceptance_requests (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id              uuid NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id            uuid NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    document_id          uuid NOT NULL REFERENCES public.client_documents(id) ON DELETE CASCADE,
    token_hash           text NOT NULL,
    status               text NOT NULL DEFAULT 'sent',
    recipient_name       text NOT NULL,
    expires_on           date NOT NULL,
    document_sha256      text NOT NULL,
    viewed_at            timestamptz,
    accepted_by_name     text,
    accepted_at          timestamptz,
    accepted_ip          text,
    accepted_user_agent  text,
    declined_at          timestamptz,
    declined_reason      text,
    signed_copy_path     text,
    created_by           uuid REFERENCES public.users(id),
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT document_acceptance_token_is_a_hash CHECK (token_hash LIKE 'sha256:%'),
    CONSTRAINT document_acceptance_status_check CHECK (status IN ('sent', 'accepted', 'declined', 'withdrawn')),
    CONSTRAINT document_acceptance_texts_check CHECK (
        length(recipient_name) BETWEEN 1 AND 200
        AND (accepted_by_name IS NULL OR length(accepted_by_name) <= 200)
        AND (declined_reason IS NULL OR length(declined_reason) <= 2000)
        AND (accepted_user_agent IS NULL OR length(accepted_user_agent) <= 500)),
    CONSTRAINT document_acceptance_accepted_has_its_copy CHECK (
        status <> 'accepted' OR (accepted_at IS NOT NULL AND accepted_by_name IS NOT NULL AND signed_copy_path IS NOT NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_document_acceptance_token ON public.document_acceptance_requests (token_hash);
CREATE INDEX IF NOT EXISTS idx_document_acceptance_document ON public.document_acceptance_requests (firm_id, document_id, created_at DESC);

-- The database refuses a row whose client, or whose maker, is another firm's (the tenant guards every firm table carries).
-- The document asked about is the request's own client's (and firm's). A foreign key to client_documents proves only that the
-- document exists; this proves whose it is. Row level, because a request is written one at a time. SECURITY DEFINER so it can see a
-- document row security hides from the writer; the search path is pinned and it takes no argument.
CREATE OR REPLACE FUNCTION public.assert_acceptance_names_a_document_of_its_client()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.client_documents d
                    WHERE d.id = NEW.document_id AND d.client_id = NEW.client_id AND d.firm_id = NEW.firm_id) THEN
        RAISE EXCEPTION 'document % is not a document of client %', NEW.document_id, NEW.client_id
              USING ERRCODE = '23514', CONSTRAINT = 'document_acceptance_document_is_its_clients';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.assert_acceptance_names_a_document_of_its_client() FROM PUBLIC;

DROP TRIGGER IF EXISTS document_acceptance_document_is_its_clients ON public.document_acceptance_requests;
CREATE TRIGGER document_acceptance_document_is_its_clients
    BEFORE INSERT OR UPDATE OF document_id, client_id, firm_id ON public.document_acceptance_requests
    FOR EACH ROW EXECUTE FUNCTION public.assert_acceptance_names_a_document_of_its_client();

SELECT public.guard_client_firm('public.document_acceptance_requests');
SELECT public.guard_member_firm('public.document_acceptance_requests');

-- A request to accept a document keeps an edit log: the row-level audit trigger records who changed a row, and when.
DROP TRIGGER IF EXISTS trg_audit_capture ON public.document_acceptance_requests;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.document_acceptance_requests
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.document_acceptance_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.document_acceptance_requests FROM PUBLIC;
REVOKE ALL ON public.document_acceptance_requests FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.document_acceptance_requests TO service_role;

-- Defence in depth, the shape every client table created since migration 370 carries: the signed-in role holds no privilege on
-- this table, and were one ever granted, the firm, the assignment scope (asked once per query, as 526 writes it) and the internal
-- practice's Partner-only rule would still apply.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['document_acceptance_requests'] LOOP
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

COMMENT ON TABLE public.document_acceptance_requests IS
    'POST-A-202: a client''s click-to-accept of a stored document through a link. Written and read by the API only. The token is kept '
    'as its hash; an accepted request names the signed copy (the document plus an audit page) in the client''s folder.';
