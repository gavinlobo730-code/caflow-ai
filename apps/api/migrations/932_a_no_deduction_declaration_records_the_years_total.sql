-- Migration 932: a no-deduction declaration records all the income the person has declared for in the year (POST-A-936).
--
-- WHAT WAS MISSING
--   A payee under sixty may give Form 15G, or Form No. 121 from tax year 2026-27, only where all the incomes it can be given for, added together, stay
--   within the amount not chargeable to tax: s.197A(1B) of the 1961 Act, "or the aggregate of the amounts of such incomes"; the Note to s.393(6) of the
--   2025 Act, "the aggregate of amounts of any income or sum"; and Form No. 121's own row 12, its declaration (iv) and Note 11 (stored texts, read
--   27-12-2026 IST). The register held only the income of the one declaration (row 10), so each was measured alone.
--
-- WHAT THIS DOES
--   Adds `aggregate_income_paise`: this declaration's income and every other declared for in the year, with whichever payer. It is recorded from the form
--   and is not worked out here, because the declarations given to other payers are not this client's to know. NULL is "not recorded", and nothing stored
--   changes. The table's privileges, policies and audit trigger are migration 852's and are not touched.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.no_deduction_declarations ADD COLUMN IF NOT EXISTS aggregate_income_paise BIGINT;

ALTER TABLE public.no_deduction_declarations DROP CONSTRAINT IF EXISTS no_deduction_declarations_aggregate_check;
ALTER TABLE public.no_deduction_declarations ADD CONSTRAINT no_deduction_declarations_aggregate_check CHECK (
    aggregate_income_paise IS NULL
    OR (aggregate_income_paise >= 0 AND aggregate_income_paise >= COALESCE(declared_amount_paise, 0)));

COMMENT ON COLUMN public.no_deduction_declarations.aggregate_income_paise IS
    'POST-A-936, migration 932. All the income declared for in the year, this declaration included (row 12 of Form No. 121). NULL is not recorded.';

COMMIT;
