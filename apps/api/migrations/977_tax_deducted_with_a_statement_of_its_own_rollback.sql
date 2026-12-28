-- Rolls back migration 977. Loses the statements prepared since, and what was recorded of those filed.
BEGIN;
DROP FUNCTION IF EXISTS public.save_tds_challan_statement(UUID, UUID, UUID, BOOLEAN, JSONB, JSONB, UUID);
DROP TABLE IF EXISTS public.tds_challan_statement_payees;
DROP TABLE IF EXISTS public.tds_challan_statements;
COMMIT;
