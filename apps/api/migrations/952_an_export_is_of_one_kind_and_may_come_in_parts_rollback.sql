-- Rollback of 952. A job of a kind only 952 knows is marked failed first: the server before it would build the books for it.
BEGIN;
DROP FUNCTION IF EXISTS public.firm_edit_log(uuid, timestamptz, uuid, integer);
DROP FUNCTION IF EXISTS public.firm_stored_files(uuid, uuid, text, integer);
DROP FUNCTION IF EXISTS public.tables_empty_for_client(uuid, uuid);
UPDATE public.data_export_jobs SET status = 'failed', finished_at = now(), error = 'This kind of export is not offered by the version now running.'
 WHERE kind <> 'books' AND status IN ('queued', 'running');
ALTER TABLE public.data_export_jobs DROP CONSTRAINT IF EXISTS data_export_jobs_parts_check;
ALTER TABLE public.data_export_jobs DROP CONSTRAINT IF EXISTS data_export_jobs_kind_check;
ALTER TABLE public.data_export_jobs DROP COLUMN IF EXISTS parts;
ALTER TABLE public.data_export_jobs DROP COLUMN IF EXISTS kind;
COMMIT;
