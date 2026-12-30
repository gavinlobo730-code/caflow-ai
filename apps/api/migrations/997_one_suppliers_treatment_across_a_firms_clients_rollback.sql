-- Rollback of migration 997. It only read.
BEGIN;
DROP FUNCTION IF EXISTS public.supplier_treatment_by_client(uuid, uuid[], date, date);
COMMIT;
