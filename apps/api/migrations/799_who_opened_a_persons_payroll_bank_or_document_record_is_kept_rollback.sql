-- Rollback of migration 799. Refused while the log holds a row: dropping it would destroy the record of who opened whose data,
-- which the owner decided is kept for 12 months at least.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.personal_data_access_log') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.personal_data_access_log) THEN
        RAISE EXCEPTION 'rollback of migration 799 refused: personal_data_access_log holds rows, and dropping it destroys them';
    END IF;
END $$;

DROP TABLE IF EXISTS public.personal_data_access_log;
DROP FUNCTION IF EXISTS public.personal_data_access_log_block_mutation();

COMMIT;
