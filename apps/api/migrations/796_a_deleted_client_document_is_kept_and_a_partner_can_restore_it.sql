-- Migration 796: a client document that is deleted is kept, with who deleted it and when, and a Partner can restore it
-- (POST-B-017, the owner's decision of 1-12-2026).
--
-- WHAT WAS WRONG
--   `DELETE /api/client-documents/{id}` (POST-A-010) removed the stored file and then the record, so a Partner's slip on the
--   Document Vault, a client's Documents tab or the portal page took the client's file away for good, with nothing to undo it
--   and nothing kept of what it was beyond the edit log's line. The owner decided on 1-12-2026 that a delete of a client
--   document is a SOFT delete: the server records who did it, a Partner can restore it inside the keeping window, and only
--   after that window is the file removed.
--
-- WHAT THIS DOES
--   Two columns on `client_documents`: `deleted_at` (when it was deleted; NULL is a live document) and `deleted_by` (the
--   member who did, the INTERNAL id, a foreign key to `public.users` like `uploaded_by`; SET NULL if that row ever goes, so a
--   deleted document is never resurrected or blocked by a member leaving). A deleted document keeps its row and its file; the
--   API reads only live ones everywhere a document is listed, opened, shared or named, and lists the deleted ones to a Partner
--   with a restore. An index serves that list.
--
-- WHAT IT DOES NOT DO
--   It removes nothing, ever. The window after which a deleted document's file is removed follows the law's keeping period
--   for books of account where the document is an accounting record, and that period, and the erasure it allows, are on the
--   owner's list (S3) for counsel; until they are answered no job removes a deleted file, which is the state the product is
--   already in for everything else.
--
-- Nothing reads the columns until the API change that follows this migration; a document deleted before then was removed
-- outright and is not recoverable here.

BEGIN;

ALTER TABLE public.client_documents ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE public.client_documents ADD COLUMN IF NOT EXISTS deleted_by UUID;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'client_documents_deleted_by_fkey'
                  AND conrelid = 'public.client_documents'::regclass) THEN
    ALTER TABLE public.client_documents
      ADD CONSTRAINT client_documents_deleted_by_fkey FOREIGN KEY (deleted_by) REFERENCES public.users(id) ON DELETE SET NULL;
  END IF;
  -- The member is recorded only on a deleted document: a live one names nobody as having deleted it.
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'client_documents_deleted_by_only_when_deleted'
                  AND conrelid = 'public.client_documents'::regclass) THEN
    ALTER TABLE public.client_documents
      ADD CONSTRAINT client_documents_deleted_by_only_when_deleted CHECK (deleted_by IS NULL OR deleted_at IS NOT NULL);
  END IF;
  -- The member named must be of the row's own firm (migration 566): its installer reads the table's member columns afresh, so
  -- `deleted_by` is asked beside `uploaded_by`.
  PERFORM public.guard_member_firm('public.client_documents');
END $$;

CREATE INDEX IF NOT EXISTS idx_client_documents_deleted
  ON public.client_documents (firm_id, client_id, deleted_at DESC) WHERE deleted_at IS NOT NULL;

COMMENT ON COLUMN public.client_documents.deleted_at IS
  'When the document was deleted (POST-B-017, migration 796). NULL is a live document. A deleted one keeps its row and its file and a Partner can restore it; the API reads only live documents everywhere else.';
COMMENT ON COLUMN public.client_documents.deleted_by IS
  'The member who deleted the document: public.users.id (the internal id), NULL on a live document.';

COMMIT;
