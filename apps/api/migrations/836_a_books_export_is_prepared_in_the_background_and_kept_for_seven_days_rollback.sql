-- Rollback of 836: the background books export. The bucket is left in place (removing a bucket that holds objects fails, and a file
-- already prepared is a client's books, which a person removes deliberately or the seven-day sweep removed already).
BEGIN;
DROP TABLE IF EXISTS public.data_export_jobs;
COMMIT;
