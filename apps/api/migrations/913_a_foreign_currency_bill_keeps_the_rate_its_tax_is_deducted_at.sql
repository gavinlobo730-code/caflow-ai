-- Migration 913: the exchange rate TDS on a foreign-currency bill is worked at (POST-A-859).
--
-- WHAT WAS WRONG
--
-- Rule 26 of the Income-tax Rules 1962 and rule 207 of the Income-tax Rules 2026 value income payable to an assessee outside India at
-- the State Bank of India's telegraphic transfer buying rate "as on the date on which the tax is required to be deducted". A bill has
-- one rate, for its books and its tax, so a bill booked at another rate withheld on another value, and the screen could only say so.
--
-- WHAT THIS DOES
--
-- A second, optional rate on the bill, with the day it was published, used for the tax alone. NULL is "not recorded": the bill's own
-- rate is used and the answer says so. Only a bill in a foreign currency may carry one. Nothing already booked changes.

BEGIN;

ALTER TABLE public.purchase_bills
  ADD COLUMN IF NOT EXISTS tds_exchange_rate      NUMERIC(18,8),
  ADD COLUMN IF NOT EXISTS tds_exchange_rate_date DATE;
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_tds_rate_is_dated_and_foreign;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_tds_rate_is_dated_and_foreign CHECK (
  (tds_exchange_rate IS NULL AND tds_exchange_rate_date IS NULL)
  OR (coalesce(tds_exchange_rate, 0) > 0 AND tds_exchange_rate_date IS NOT NULL AND txn_currency <> 'INR')) NOT VALID;
ALTER TABLE public.purchase_bills VALIDATE CONSTRAINT purchase_bills_tds_rate_is_dated_and_foreign;
COMMENT ON COLUMN public.purchase_bills.tds_exchange_rate IS
  'POST-A-859, migration 913. The State Bank of India telegraphic transfer buying rate the tax was deducted at (rule 26 of the 1962 '
  'Rules, rule 207 of the 2026 Rules). Used for TDS alone. NULL: not recorded, and exchange_rate was used.';
COMMENT ON COLUMN public.purchase_bills.tds_exchange_rate_date IS
  'POST-A-859, migration 913. The day tds_exchange_rate was published for.';

COMMIT;
