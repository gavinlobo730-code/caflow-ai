-- Rollback for 976. The list, its ticks and anything a person added to it go; no firm's record is in it.
BEGIN;
DROP TABLE IF EXISTS public.gst_rate_list;
DROP FUNCTION IF EXISTS public.gst_rate_list_change_unticks();
COMMIT;
