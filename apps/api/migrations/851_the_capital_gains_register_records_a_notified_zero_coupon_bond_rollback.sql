-- Rollback of migration 851.
BEGIN;
ALTER TABLE public.capital_gains DROP COLUMN IF EXISTS is_zero_coupon_bond;
COMMIT;
