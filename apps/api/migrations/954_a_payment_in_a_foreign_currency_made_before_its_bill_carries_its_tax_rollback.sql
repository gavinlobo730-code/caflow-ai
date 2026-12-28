-- Rollback of migration 954. The tax already deducted stays as it was booked; the rate it was worked at, and what a bill took of an advance in
-- its own currency, are lost, so a later bill to the same supplier would be charged on a sum already taxed. A payment whose base is more than
-- its amount in rupees (the tax's rate was above the bank's) does not satisfy the older rule, which is added back without checking what is there.
BEGIN;
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_advance_in_its_currency_is_within_the_bill;
ALTER TABLE public.purchase_payments DROP CONSTRAINT IF EXISTS purchase_payments_tds_rate_is_dated_and_foreign;
ALTER TABLE public.purchase_payments DROP CONSTRAINT IF EXISTS purchase_payments_tds_within_the_payment;
ALTER TABLE public.purchase_payments ADD CONSTRAINT purchase_payments_tds_within_the_payment CHECK (
  COALESCE(tds_paise, 0) >= 0 AND COALESCE(tds_surcharge_paise, 0) >= 0 AND COALESCE(tds_cess_paise, 0) >= 0
  AND COALESCE(tds_paise, 0) <= COALESCE(amount_paise, 0) AND COALESCE(tds_base_paise, 0) <= COALESCE(amount_paise, 0)) NOT VALID;
ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS tds_advance_adjusted_txn;
ALTER TABLE public.purchase_payments DROP COLUMN IF EXISTS tds_base_txn, DROP COLUMN IF EXISTS tds_exchange_rate_date,
  DROP COLUMN IF EXISTS tds_exchange_rate;
COMMIT;
