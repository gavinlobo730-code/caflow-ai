ALTER TABLE public.income_tax_asset_blocks DROP CONSTRAINT IF EXISTS income_tax_asset_blocks_transfer_expense_paise_check;
ALTER TABLE public.income_tax_asset_blocks DROP COLUMN IF EXISTS transfer_expense_paise;
ALTER TABLE public.capital_gains DROP CONSTRAINT IF EXISTS capital_gains_transfer_expense_paise_check;
ALTER TABLE public.capital_gains DROP COLUMN IF EXISTS transfer_expense_paise;
