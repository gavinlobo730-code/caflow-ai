-- Rolls back migration 970. The function holds no data.
BEGIN;
DROP FUNCTION IF EXISTS public.gstr9_inward_by_code(UUID, UUID, DATE, DATE, TEXT, BOOLEAN);
COMMIT;
