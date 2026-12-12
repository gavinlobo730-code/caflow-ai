-- 834: a client's document sits in a folder, and a firm may name document types of its own (POST-A-203, slice 1).
--
-- WHAT WAS MISSING
--   A client's documents (`client_documents`, the vault and a client's Documents tab) already keep versions (`version`,
--   `parent_document_id`) and a financial year, but every document of a client sat in one flat list, the six categories the
--   route allows (Identity, GST, Income Tax, MCA, Financials, Other) were the only types there were, and nothing could rename
--   or move a document once uploaded.
--
-- WHAT THIS ADDS
--   1. `client_documents.folder`: a slash path within the client ("Audit 2025-26/Bank"), NULL for the client's top level. It
--      is a label on the record and NOT a storage path: the file stays at `{firm_id}/{client_id}/...`, the shape migration
--      469's Storage policies read, and moving a document changes this column and nothing in Storage. Bounded and shaped here
--      (no empty segment, no leading or trailing slash, at most 200 characters, at most six levels) so a stored value is one
--      the screen can draw as a path.
--   2. `client_document_types`: the types a firm adds beyond the six (a "Sale deed", a "Board resolution"). One row per firm
--      and name, the name compared without case. `client_documents.doc_type` stays a plain text column with no constraint of
--      its own, as it has been since migration 023: the route is the vocabulary, the six plus the firm's own.
--
-- The table is written and read by the API's privileged client alone: row security is on, no policy, and the signed-in role
-- holds no privilege on it, the shape of the other tables only the API reaches. `guard_member_firm` holds `created_by` to a
-- member of the row's own firm.

BEGIN;

ALTER TABLE public.client_documents ADD COLUMN IF NOT EXISTS folder text;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'client_documents_folder_is_a_path') THEN
        ALTER TABLE public.client_documents ADD CONSTRAINT client_documents_folder_is_a_path CHECK (
            folder IS NULL OR (
                length(folder) BETWEEN 1 AND 200
                AND folder !~ '(^/|/$|//)'
                AND folder !~ '(^\s|\s$|\s/|/\s)'
                AND array_length(string_to_array(folder, '/'), 1) <= 6
            ));
    END IF;
END $$;

COMMENT ON COLUMN public.client_documents.folder IS
    'The folder the document is filed in within its client, a slash path ("Audit 2025-26/Bank"); NULL is the client''s top level. A label on the record, never the storage path (POST-A-203).';

CREATE INDEX IF NOT EXISTS idx_client_documents_client_folder
    ON public.client_documents (client_id, folder) WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS public.client_document_types (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id     uuid NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    name        text NOT NULL,
    created_by  uuid REFERENCES public.users(id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT client_document_types_name_check CHECK (length(btrim(name)) BETWEEN 1 AND 60 AND name = btrim(name))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_client_document_types_firm_name
    ON public.client_document_types (firm_id, lower(name));

COMMENT ON TABLE public.client_document_types IS
    'Document types a firm adds beyond the six built-in categories (POST-A-203). Written by the API only.';

SELECT public.guard_member_firm('public.client_document_types');

-- A firm's own document type keeps an edit log: the row-level audit trigger records who changed a row, and when.
DROP TRIGGER IF EXISTS trg_audit_capture ON public.client_document_types;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.client_document_types
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.client_document_types ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.client_document_types FROM anon, authenticated;
GRANT ALL ON public.client_document_types TO service_role;

DO $$
BEGIN
    IF has_table_privilege('authenticated', 'public.client_document_types', 'SELECT') THEN
        RAISE EXCEPTION 'migration 834: the signed-in role can still read client_document_types';
    END IF;
END $$;

COMMIT;
