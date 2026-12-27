-- Rollback of migration 929: the record of when a client's papers came in goes with its table. The API must be rolled back before this.
BEGIN;
DROP TABLE IF EXISTS public.itr_papers_received;
COMMIT;
