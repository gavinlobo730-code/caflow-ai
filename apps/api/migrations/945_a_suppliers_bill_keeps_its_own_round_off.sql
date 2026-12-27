-- 945: a supplier's bill keeps its own round-off, and says when its tax is the paper's figure (POST-A-948).
--
-- `purchase_bills` had no place for a round-off, so a bill of 1,18,000.40 rounded by the supplier to 1,18,000.00 was owed at a figure that is on no paper,
-- and the forty paise stayed unpaid on the supplier's account. `client_sales_invoices` has had the column since migration 174.
--
-- Both columns are the API's own to write, like every other of this table (migration 563), and need no grant.

ALTER TABLE public.purchase_bills
  ADD COLUMN IF NOT EXISTS round_off_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS tax_as_printed BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_round_off_is_under_a_rupee;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_round_off_is_under_a_rupee CHECK (round_off_paise BETWEEN -99 AND 99);

COMMENT ON COLUMN public.purchase_bills.round_off_paise IS
  'What the supplier added to (or took off) the value and the tax to reach the total on the bill. Under a rupee. Posted to Round Off; no part of the value of supply.';
COMMENT ON COLUMN public.purchase_bills.tax_as_printed IS
  'The tax on the lines is the figure on the supplier''s bill, within a rupee of what the lines work out to, and not our own working.';
