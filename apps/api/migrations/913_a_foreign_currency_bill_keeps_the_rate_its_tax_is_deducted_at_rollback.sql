-- Rollback of migration 913. The tax already deducted stays as it was booked; the rate it was worked at is lost.
BEGIN;
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_tds_rate_is_dated_and_foreign;
ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS tds_exchange_rate, DROP COLUMN IF EXISTS tds_exchange_rate_date;
COMMIT;
