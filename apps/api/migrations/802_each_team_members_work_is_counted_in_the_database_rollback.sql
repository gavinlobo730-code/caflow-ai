-- Rollback of migration 802: the function holds no data, so it is dropped.

BEGIN;

DROP FUNCTION IF EXISTS public.team_performance(uuid, date, date, date, uuid[]);

COMMIT;
