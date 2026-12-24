-- Migration 882: a fixed deposit keeps the terms its maturity amount is worked out from, and may have none (POST-A-266).
--
-- WHAT WAS WRONG
--   public.fixed_deposits.maturity_amount_paise was NOT NULL, so a deposit recorded without the receipt's amount had to be given one: the
--   screen raised the term to a power of a year (annual compounding), which is no bank's rule, and stored it flagged as an estimate
--   (migration 521). How a deposit compounds, and how the days left after the last whole period are paid, are terms of that deposit.
--
-- WHAT THIS DOES
--   * interest_terms: 'paid_out' (interest paid as it falls due), 'at_maturity' (simple interest, paid with the principal) or 'compounded';
--   * compounding_months: 1, 3, 6 or 12, present exactly when the interest is compounded;
--   * days_left_terms: 'simple_365', 'simple_actual' or 'none', how the days left over (or every day of a simple deposit) are paid;
--   * maturity_amount_paise may be NULL: neither the receipt's amount nor the terms were given, so it is not known, and is shown as that.
--   An amount said to be the receipt's (maturity_amount_is_estimate false) must be there.
--
-- READ FROM PRODUCTION on 24-12-2026 (IST), read-only: public.fixed_deposits holds 0 rows, so nothing is relabelled. No row is changed. The
-- table's policies and grants are not touched (the API alone reaches it, migration 806). Additive and safe to run twice.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.fixed_deposits
    ADD COLUMN IF NOT EXISTS interest_terms text,
    ADD COLUMN IF NOT EXISTS compounding_months smallint,
    ADD COLUMN IF NOT EXISTS days_left_terms text;

ALTER TABLE public.fixed_deposits ALTER COLUMN maturity_amount_paise DROP NOT NULL;

ALTER TABLE public.fixed_deposits DROP CONSTRAINT IF EXISTS fixed_deposits_terms_are_known;
ALTER TABLE public.fixed_deposits ADD CONSTRAINT fixed_deposits_terms_are_known CHECK (
    (interest_terms IS NULL OR interest_terms IN ('paid_out', 'at_maturity', 'compounded'))
    AND (compounding_months IS NULL OR compounding_months IN (1, 3, 6, 12))
    AND (days_left_terms IS NULL OR days_left_terms IN ('simple_365', 'simple_actual', 'none'))
    AND ((COALESCE(interest_terms, '') = 'compounded') = (compounding_months IS NOT NULL)));

ALTER TABLE public.fixed_deposits DROP CONSTRAINT IF EXISTS fixed_deposits_a_receipts_amount_is_there;
ALTER TABLE public.fixed_deposits ADD CONSTRAINT fixed_deposits_a_receipts_amount_is_there CHECK (
    maturity_amount_is_estimate OR maturity_amount_paise IS NOT NULL);

COMMENT ON COLUMN public.fixed_deposits.maturity_amount_is_estimate IS
    'false: the CA typed the amount on the deposit receipt. true: maturity_amount_paise was worked out from the terms on this row, or is NULL because neither was given. Migrations 521 and 882.';
COMMENT ON COLUMN public.fixed_deposits.interest_terms IS
    'How the receipt says the interest is paid: paid_out, at_maturity or compounded. NULL: not recorded. Migration 882.';

COMMIT;
