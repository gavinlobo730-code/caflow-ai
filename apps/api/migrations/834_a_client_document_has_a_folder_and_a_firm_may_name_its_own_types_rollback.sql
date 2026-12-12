-- Rollback of 834: a client document's folder and the firm's own document types. A document filed under a firm's own type keeps
-- that word in `client_documents.doc_type`, which has no constraint of its own.
BEGIN;
DROP TABLE IF EXISTS public.client_document_types;
DROP INDEX IF EXISTS public.idx_client_documents_client_folder;
ALTER TABLE public.client_documents DROP CONSTRAINT IF EXISTS client_documents_folder_is_a_path;
ALTER TABLE public.client_documents DROP COLUMN IF EXISTS folder;
COMMIT;
