-- Rollback of migration 961: the list is gone, the count stays.
DROP FUNCTION IF EXISTS public.team_late_filings(uuid, date, date, uuid[]);
