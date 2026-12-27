-- Rollback of migration 931: who signs a client's TDS statements goes with its table. The API must be rolled back before this.
BEGIN;
DROP TABLE IF EXISTS public.client_tds_signatories;
COMMIT;
