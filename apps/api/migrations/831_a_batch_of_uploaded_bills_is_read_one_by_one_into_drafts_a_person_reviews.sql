-- POST-B-083 (decided by the owner on 29-11-2026): a CA drops a batch of supplier bills, each is read in the background, and every
-- bill becomes a DRAFT in a review queue with its confidence, the totals check and any near-duplicate warning; a person approves
-- each and nothing posts by itself. This table is the queue: one row per uploaded file, from waiting to a draft, a supplier to
-- pick, or a failure said in words. The file is stored in the client's own folder, where a bill's attachment already lives.
-- A signed-in session reaches nothing here (no grant, row security on with no policy): the API reads and writes it, naming the
-- firm and the client it has asserted. One transaction, as every migration is.

CREATE TABLE IF NOT EXISTS public.bill_upload_items (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id        uuid NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id      uuid NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    batch_id       uuid NOT NULL,
    file_name      text NOT NULL,
    storage_path   text,
    content_type   text,
    status         text NOT NULL DEFAULT 'waiting',
    reading        jsonb,
    warnings       jsonb NOT NULL DEFAULT '[]'::jsonb,
    error          text,
    bill_id        uuid REFERENCES public.purchase_bills(id) ON DELETE SET NULL,
    uploaded_by    uuid REFERENCES public.users(id),
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT bill_upload_items_status_check
        CHECK (status IN ('waiting', 'reading', 'drafted', 'needs_vendor', 'failed')),
    CONSTRAINT bill_upload_items_file_name_check CHECK (length(file_name) BETWEEN 1 AND 255),
    CONSTRAINT bill_upload_items_error_check CHECK (error IS NULL OR length(error) <= 2000),
    CONSTRAINT bill_upload_items_drafted_has_a_bill CHECK (status <> 'drafted' OR bill_id IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_bill_upload_items_client ON public.bill_upload_items (firm_id, client_id, created_at DESC);

-- The database refuses a row whose client, or whose uploader, is another firm's (the tenant guards every firm table carries).
SELECT public.guard_client_firm('public.bill_upload_items');
SELECT public.guard_member_firm('public.bill_upload_items');

-- An uploaded bill's queue row keeps an edit log: the row-level audit trigger records who changed it, and when.
DROP TRIGGER IF EXISTS trg_audit_capture ON public.bill_upload_items;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.bill_upload_items
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.bill_upload_items ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.bill_upload_items FROM PUBLIC;
REVOKE ALL ON public.bill_upload_items FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.bill_upload_items TO service_role;

-- Defence in depth, the shape every client table created since migration 370 carries: the signed-in role holds no privilege on
-- this table, and were one ever granted, the firm, the assignment scope (asked once per query, as 526 writes it) and the internal
-- practice's Partner-only rule would still apply.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['bill_upload_items'] LOOP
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

COMMENT ON TABLE public.bill_upload_items IS
    'POST-B-083: the batch bill upload queue, one row per uploaded file. Written and read by the API only. A row ends as a DRAFT bill '
    'a person reviews, a supplier to pick, or a failure in words; nothing here posts.';
