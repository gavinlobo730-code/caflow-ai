-- Rollback of migration 796. REFUSED while any client document is deleted: dropping the columns would make every deleted
-- document live again, in every list and in the client's portal, which is worse than keeping the columns. Restore or keep them
-- first (the API change that reads the columns must be rolled back before this runs).
BEGIN;

DO $$
DECLARE n bigint;
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'client_documents'
             AND column_name = 'deleted_at') THEN
    EXECUTE 'SELECT count(*) FROM public.client_documents WHERE deleted_at IS NOT NULL' INTO n;
    IF n > 0 THEN
      RAISE EXCEPTION 'Rollback of 796 refused: % client document(s) are deleted, and dropping the columns would make them live again.', n;
    END IF;
  END IF;
END $$;

DROP INDEX IF EXISTS public.idx_client_documents_deleted;
ALTER TABLE public.client_documents DROP CONSTRAINT IF EXISTS client_documents_deleted_by_only_when_deleted;
ALTER TABLE public.client_documents DROP CONSTRAINT IF EXISTS client_documents_deleted_by_fkey;
-- Migration 566's guard, reinstalled for the member columns that remain (`uploaded_by`) BEFORE the column goes: its update trigger
-- names `deleted_by` and would hold the column.
SELECT public.guard_member_firm('public.client_documents');
ALTER TABLE public.client_documents DROP COLUMN IF EXISTS deleted_by;
ALTER TABLE public.client_documents DROP COLUMN IF EXISTS deleted_at;

COMMIT;
