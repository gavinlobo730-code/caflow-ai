-- Rollback of migration 801. Refused while the table holds a row: dropping it would lose which stored certificate is whose, and the
-- files would stay in storage with nothing naming them.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.employee_tax_certificates') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.employee_tax_certificates) THEN
        RAISE EXCEPTION 'rollback of migration 801 refused: employee_tax_certificates holds certificates';
    END IF;
END $$;

DROP TABLE IF EXISTS public.employee_tax_certificates;

COMMIT;
