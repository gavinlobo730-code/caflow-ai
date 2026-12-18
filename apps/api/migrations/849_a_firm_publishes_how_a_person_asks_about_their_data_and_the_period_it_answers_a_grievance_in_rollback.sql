-- Rollback of migration 849. Refused while a request was made through a portal, because dropping the column would make it read as
-- one the firm recorded. The notices are what the firm published; dropping them loses the firm's own words, so it is refused while
-- one is held as well.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.data_rights_notices') IS NOT NULL AND EXISTS (SELECT 1 FROM public.data_rights_notices) THEN
        RAISE EXCEPTION 'rollback of migration 849 refused: a firm''s published notice is held, and dropping it destroys it';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'data_principal_requests'
                 AND column_name = 'raised_through')
       AND EXISTS (SELECT 1 FROM public.data_principal_requests WHERE raised_through <> 'firm') THEN
        RAISE EXCEPTION 'rollback of migration 849 refused: a request was made through a portal, and dropping the column hides it';
    END IF;
END $$;

ALTER TABLE public.data_principal_requests DROP CONSTRAINT IF EXISTS data_principal_requests_raised_through_check;
ALTER TABLE public.data_principal_requests DROP COLUMN IF EXISTS raised_through;
DROP TABLE IF EXISTS public.data_rights_notices;

COMMIT;
