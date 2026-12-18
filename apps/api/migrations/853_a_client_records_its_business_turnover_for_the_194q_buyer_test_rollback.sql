-- Rollback of migration 853. Refused while a turnover is held, because dropping it would silently return every 194Q computation
-- to applying the section without the buyer test.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.client_business_turnover') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.client_business_turnover) THEN
        RAISE EXCEPTION 'rollback refused: a client business turnover is held';
    END IF;
END $$;
DROP TABLE IF EXISTS public.client_business_turnover;
COMMIT;
