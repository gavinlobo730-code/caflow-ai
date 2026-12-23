-- Rollback of migration 869. WHAT IS LOST: every client's stated business for clause 40 and every ledger marked as a manufacturing cost.
-- Nothing else holds them. The API must be rolled back first: it reads both and calls the function.
BEGIN;
DROP FUNCTION IF EXISTS public.production_year_totals(uuid, uuid, date, date);
DROP TABLE IF EXISTS public.manufacturing_ledgers;
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_clause_40_concern_is_known;
ALTER TABLE public.clients DROP COLUMN IF EXISTS clause_40_concern;
COMMIT;
