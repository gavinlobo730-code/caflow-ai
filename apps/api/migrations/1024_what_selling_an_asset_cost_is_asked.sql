-- 1024: what it cost to sell a capital asset is asked (POST-A-998).
--
-- S.48(i) of the Income-tax Act 1961 takes "expenditure incurred wholly and exclusively in connection with such transfer" off the price before there is a gain,
-- and so do s.50AA(ii) and, for a block of depreciable assets, s.50(1)(i) (ss.72(1)(a), 76(3) and 74(2)(a) of the 2025 Act). Nothing held the figure, so every gain
-- was worked as if selling cost nothing: too high, and with it the tax. The register of gains and the register of blocks each keep it now.
--
-- NULL on every row there is: NULL is NOT RECORDED, and 0 is that nothing was spent.
ALTER TABLE public.capital_gains
  ADD COLUMN IF NOT EXISTS transfer_expense_paise BIGINT;
ALTER TABLE public.capital_gains DROP CONSTRAINT IF EXISTS capital_gains_transfer_expense_paise_check;
ALTER TABLE public.capital_gains ADD CONSTRAINT capital_gains_transfer_expense_paise_check
  CHECK (transfer_expense_paise IS NULL OR transfer_expense_paise >= 0);

ALTER TABLE public.income_tax_asset_blocks
  ADD COLUMN IF NOT EXISTS transfer_expense_paise BIGINT;
ALTER TABLE public.income_tax_asset_blocks DROP CONSTRAINT IF EXISTS income_tax_asset_blocks_transfer_expense_paise_check;
ALTER TABLE public.income_tax_asset_blocks ADD CONSTRAINT income_tax_asset_blocks_transfer_expense_paise_check
  CHECK (transfer_expense_paise IS NULL OR transfer_expense_paise >= 0);

COMMENT ON COLUMN public.capital_gains.transfer_expense_paise IS
  'What was spent wholly and exclusively on the sale (s.48(i)): brokerage, stamp duty paid by the seller, legal fees. Never securities transaction tax. NULL is NOT RECORDED.';
COMMENT ON COLUMN public.income_tax_asset_blocks.transfer_expense_paise IS
  'What selling the assets that left this block in the year cost (s.50(1)(i)). NULL is NOT RECORDED, and is asked for where s.50 makes a gain or a loss.';
