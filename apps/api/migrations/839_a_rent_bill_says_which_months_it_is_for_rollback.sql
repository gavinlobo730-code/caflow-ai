-- Rollback of migration 839. Refused while a bill records rent months or the tax it withheld for each: without them a bill for a
-- quarter would read as one month's rent, and a later bill of the month would credit the wrong tax. Otherwise the check and the three
-- columns are dropped.

BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.purchase_bills WHERE rent_month_from IS NOT NULL OR tds_by_month IS NOT NULL) THEN
        RAISE EXCEPTION 'rollback of migration 839 refused: a purchase bill records the months its rent is for';
    END IF;
END $$;

ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_rent_months_check;
ALTER TABLE public.purchase_bills
    DROP COLUMN IF EXISTS tds_by_month,
    DROP COLUMN IF EXISTS rent_month_count,
    DROP COLUMN IF EXISTS rent_month_from;

COMMIT;
