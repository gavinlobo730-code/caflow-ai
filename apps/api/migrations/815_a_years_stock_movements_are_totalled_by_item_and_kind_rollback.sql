-- Rollback of migration 815: the function reads only, so it is dropped with nothing to keep.

BEGIN;

DROP FUNCTION IF EXISTS public.stock_movement_totals(uuid, uuid, date, date);

COMMIT;
