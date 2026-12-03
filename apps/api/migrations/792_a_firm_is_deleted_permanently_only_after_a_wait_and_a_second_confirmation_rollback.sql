-- Rollback of migration 792: drops the record of permanent-deletion requests (POST-B-350). A request waiting at the time is lost
-- with it, and the API code that reads the table must be rolled back first.
BEGIN;
DROP TABLE IF EXISTS public.platform_purge_requests;
COMMIT;
