-- Rollback of migration 800. Refused while either register holds a row: dropping it would destroy the record of a person's request
-- or of a breach.

BEGIN;

DO $$
BEGIN
    IF (to_regclass('public.data_principal_requests') IS NOT NULL AND EXISTS (SELECT 1 FROM public.data_principal_requests))
       OR (to_regclass('public.personal_data_breaches') IS NOT NULL AND EXISTS (SELECT 1 FROM public.personal_data_breaches)) THEN
        RAISE EXCEPTION 'rollback of migration 800 refused: a register holds rows, and dropping it destroys them';
    END IF;
END $$;

DROP TABLE IF EXISTS public.data_principal_requests;
DROP TABLE IF EXISTS public.personal_data_breaches;

COMMIT;
