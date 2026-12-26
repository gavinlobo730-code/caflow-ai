-- Rollback of migration 911. The recorded openings, the months recorded as furnished early and the day the first registration ended go
-- with their columns; nothing was posted, filed or locked from them.
BEGIN;
DROP TABLE IF EXISTS public.gst_iff_furnished;
DROP TABLE IF EXISTS public.gst_portal_statement_openings;
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_gst_registration_ends_after_it_begins;
ALTER TABLE public.clients DROP COLUMN IF EXISTS gst_registration_end_date;
COMMIT;
