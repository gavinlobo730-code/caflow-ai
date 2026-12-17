-- Migration 839: a rent bill says which months it is for, and records the tax it withheld for each (POST-A-723).
--
-- WHAT WAS WRONG
--   The s.194-I limit was tested on each bill against Rs 50,000 on its own. The proviso to s.194-I (as the Finance Act 2025's s.64 put
--   it; docs/compliance/sources/income-tax/ita-1961-pages-0701-0800.txt) excuses rent "credited or paid for a month or part of a month
--   by such person to the account of, or to, the payee" up to fifty thousand rupees, and the 2025 Act's s.393(1) Table Sl. No. 2(ii)
--   keeps "Rs 50,000 for a month or part of a month" with s.393(1)(a)'s "on the entire amount". So two Rs 30,000 bills from one
--   landlord for one month withheld nothing, and a Rs 1,20,000 bill for a quarter was charged as if it were one month's rent.
--
-- WHAT THIS DOES
--   1. `purchase_bills.rent_month_from` and `rent_month_count`: the first month the rent on a bill is for (its first day) and how many
--      months it covers, one to twelve. Both NULL: the month of the bill's own date, which is every bill written before this.
--   2. `purchase_bills.tds_by_month`: the tax the bill withheld FOR each month it is for, {"YYYY-MM": paise}, written by the API
--      (services/vendor_tds._resolve_rent_by_month) so a later bill of the same month credits exactly what was withheld for that
--      month (s.200). NULL on any bill that is not rent and on every bill written before this, whose tax is read as spread evenly
--      over its months, which is exact for them since one bill had one rate.
--   3. A CHECK that the pair is both NULL or a first day with a count from one to twelve.
--
-- WHO: unchanged. purchase_bills is written by the API alone (migration 563); nothing is granted to the signed-in or anonymous roles.
-- The issued-document guard of migration 541 freezes every column it does not list, so these three are frozen on a received bill
-- with the rest of its particulars.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.purchase_bills
    ADD COLUMN IF NOT EXISTS rent_month_from DATE,
    ADD COLUMN IF NOT EXISTS rent_month_count SMALLINT,
    ADD COLUMN IF NOT EXISTS tds_by_month JSONB;

COMMENT ON COLUMN public.purchase_bills.rent_month_from IS
    'Rent only (s.194-I, POST-A-723): the first month this bill''s rent is for, as its first day. NULL with rent_month_count: the month of bill_date.';
COMMENT ON COLUMN public.purchase_bills.rent_month_count IS
    'Rent only (s.194-I, POST-A-723): how many months from rent_month_from the rent is for, one to twelve.';
COMMENT ON COLUMN public.purchase_bills.tds_by_month IS
    'Rent only (s.194-I, POST-A-723): the tax this bill withheld for each month it is for, {"YYYY-MM": paise}, written by the API. NULL: spread evenly over its months.';

ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_rent_months_check;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_rent_months_check CHECK (
    (rent_month_from IS NULL AND rent_month_count IS NULL)
    OR (rent_month_from IS NOT NULL AND rent_month_count BETWEEN 1 AND 12
        AND EXTRACT(DAY FROM rent_month_from) = 1)
);

COMMIT;
