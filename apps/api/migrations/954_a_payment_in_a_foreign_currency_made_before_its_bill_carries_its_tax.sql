-- Migration 954: tax deducted on an advance paid in a foreign currency (POST-B-136).
--
-- WHAT WAS WRONG
--
-- Section 195 of the Income-tax Act 1961 deducts "at the time of credit of such income to the account of the payee or at the time of
-- payment thereof ... whichever is earlier", and section 393(2)(b) of the Income-tax Act 2025 says the same. A payment in rupees made
-- before its bill has withheld since migration 358. One in a foreign currency said only that it had not. And a bill that came after an
-- advance to a supplier outside India was charged on its whole value, so a sum already taxed when it was paid was taxed again.
--
-- WHAT THIS DOES
--
-- purchase_payments.tds_exchange_rate and its day: the rate the law names for the tax (rule 26 of the 1962 Rules, rule 207 of the 2026
-- Rules), as purchase_bills has had since migration 913. NULL: the payment's own rate was used.
-- purchase_payments.tds_base_txn: the advance the tax was worked on, in the payment's currency. purchase_bills.tds_advance_adjusted_txn:
-- how much of a bill was already charged as an advance, in the bill's currency. An advance of 1,000 dollars is 1,000 dollars of the
-- bill whatever each day's rate makes of it in rupees, so it is counted in dollars.
--
-- THE CHECK ON THE BASE IS RESTATED FOR A FOREIGN PAYMENT. Migration 358 held tds_base_paise to amount_paise. On a foreign payment the
-- base is valued at the tax's rate and the amount at the bank's, so the base may be the larger in rupees and is held in the currency
-- instead. A payment in rupees is held exactly as before. Nothing already recorded changes.

BEGIN;

ALTER TABLE public.purchase_payments
  ADD COLUMN IF NOT EXISTS tds_exchange_rate      NUMERIC(18,8),
  ADD COLUMN IF NOT EXISTS tds_exchange_rate_date DATE,
  ADD COLUMN IF NOT EXISTS tds_base_txn           BIGINT;
ALTER TABLE public.purchase_bills
  ADD COLUMN IF NOT EXISTS tds_advance_adjusted_txn BIGINT;

ALTER TABLE public.purchase_payments DROP CONSTRAINT IF EXISTS purchase_payments_tds_within_the_payment;
ALTER TABLE public.purchase_payments ADD CONSTRAINT purchase_payments_tds_within_the_payment CHECK (
  COALESCE(tds_paise, 0) >= 0
  AND COALESCE(tds_surcharge_paise, 0) >= 0
  AND COALESCE(tds_cess_paise, 0) >= 0
  AND COALESCE(tds_paise, 0) <= COALESCE(amount_paise, 0)
  AND CASE WHEN txn_currency = 'INR'
           THEN tds_base_txn IS NULL AND COALESCE(tds_base_paise, 0) <= COALESCE(amount_paise, 0)
           ELSE COALESCE(tds_base_txn, 0) BETWEEN 0 AND COALESCE(txn_amount, 0)
                AND (COALESCE(tds_base_txn, 0) > 0) = (COALESCE(tds_base_paise, 0) > 0)
      END) NOT VALID;
ALTER TABLE public.purchase_payments VALIDATE CONSTRAINT purchase_payments_tds_within_the_payment;

ALTER TABLE public.purchase_payments DROP CONSTRAINT IF EXISTS purchase_payments_tds_rate_is_dated_and_foreign;
ALTER TABLE public.purchase_payments ADD CONSTRAINT purchase_payments_tds_rate_is_dated_and_foreign CHECK (
  (tds_exchange_rate IS NULL AND tds_exchange_rate_date IS NULL)
  OR (coalesce(tds_exchange_rate, 0) > 0 AND tds_exchange_rate_date IS NOT NULL AND txn_currency <> 'INR')) NOT VALID;
ALTER TABLE public.purchase_payments VALIDATE CONSTRAINT purchase_payments_tds_rate_is_dated_and_foreign;

ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_advance_in_its_currency_is_within_the_bill;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_advance_in_its_currency_is_within_the_bill CHECK (
  tds_advance_adjusted_txn IS NULL
  OR (txn_currency <> 'INR' AND tds_advance_adjusted_txn BETWEEN 1 AND COALESCE(txn_taxable, 0))) NOT VALID;
ALTER TABLE public.purchase_bills VALIDATE CONSTRAINT purchase_bills_advance_in_its_currency_is_within_the_bill;

COMMENT ON COLUMN public.purchase_payments.tds_exchange_rate IS
  'POST-B-136, migration 954. The State Bank of India telegraphic transfer buying rate the tax on this advance was deducted at (rule 26 of '
  'the 1962 Rules, rule 207 of the 2026 Rules). Used for TDS alone. NULL: not recorded, and exchange_rate was used.';
COMMENT ON COLUMN public.purchase_payments.tds_exchange_rate_date IS
  'POST-B-136, migration 954. The day tds_exchange_rate was published for.';
COMMENT ON COLUMN public.purchase_payments.tds_base_txn IS
  'POST-B-136, migration 954. The advance tds_paise was worked on, in txn_currency minor units. NULL on a rupee payment, whose base is '
  'tds_base_paise.';
COMMENT ON COLUMN public.purchase_bills.tds_advance_adjusted_txn IS
  'POST-B-136, migration 954. How much of this bill was already charged to TDS as an advance to a supplier outside India, in txn_currency '
  'minor units. NULL on every other bill; tds_advance_adjusted_paise is the same in rupees at the rate of the bill.';

COMMIT;
