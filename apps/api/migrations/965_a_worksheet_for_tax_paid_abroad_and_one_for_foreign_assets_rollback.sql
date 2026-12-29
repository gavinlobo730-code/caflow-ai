-- Rollback of migration 965. The narrower list cannot stand beside a row of either new kind, so what was typed into those two worksheets is deleted first.
DELETE FROM public.income_tax_worksheets WHERE worksheet_kind IN ('foreign_tax_credit', 'foreign_assets');
ALTER TABLE public.income_tax_worksheets
    DROP CONSTRAINT IF EXISTS income_tax_worksheets_worksheet_kind_check;
ALTER TABLE public.income_tax_worksheets
    ADD CONSTRAINT income_tax_worksheets_worksheet_kind_check CHECK (worksheet_kind IN ('house_property', 'salary'));
COMMENT ON COLUMN public.income_tax_worksheets.worksheet_kind IS NULL;
