-- Rollback of migration 882. Refuses while a deposit has no maturity amount, because the column cannot be made NOT NULL again over it and
-- inventing an amount is what 882 stopped.

BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.fixed_deposits WHERE maturity_amount_paise IS NULL) THEN
        RAISE EXCEPTION 'A fixed deposit has no maturity amount recorded. Type its receipt''s amount before this is rolled back.';
    END IF;
END $$;

ALTER TABLE public.fixed_deposits DROP CONSTRAINT IF EXISTS fixed_deposits_a_receipts_amount_is_there;
ALTER TABLE public.fixed_deposits DROP CONSTRAINT IF EXISTS fixed_deposits_terms_are_known;
ALTER TABLE public.fixed_deposits ALTER COLUMN maturity_amount_paise SET NOT NULL;
ALTER TABLE public.fixed_deposits
    DROP COLUMN IF EXISTS days_left_terms,
    DROP COLUMN IF EXISTS compounding_months,
    DROP COLUMN IF EXISTS interest_terms;
COMMENT ON COLUMN public.fixed_deposits.maturity_amount_is_estimate IS
    'true: maturity_amount_paise is the product''s estimate (annual compounding); false: the CA typed the amount on the deposit receipt. Migration 521.';

COMMIT;
