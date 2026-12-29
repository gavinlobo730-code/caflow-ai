-- Rollback of migration 966. The narrower lists cannot stand beside a row of a new value. What was typed into the two new worksheets is deleted, and a
-- co-operative society's saved computation, which may be pinned to a filing, is kept with its working and marked "normal", the nearest value the older list has.
DELETE FROM public.income_tax_worksheets WHERE worksheet_kind IN ('trust_income', 'section_80p');
ALTER TABLE public.income_tax_worksheets
    DROP CONSTRAINT IF EXISTS income_tax_worksheets_worksheet_kind_check;
ALTER TABLE public.income_tax_worksheets
    ADD CONSTRAINT income_tax_worksheets_worksheet_kind_check
    CHECK (worksheet_kind IN ('house_property', 'salary', 'foreign_tax_credit', 'foreign_assets'));

UPDATE public.tax_computation_snapshots SET regime = 'normal' WHERE regime IN ('cooperative_society', '115BAD', '115BAE');
ALTER TABLE public.tax_computation_snapshots
    DROP CONSTRAINT IF EXISTS tax_computation_snapshots_regime_check;
ALTER TABLE public.tax_computation_snapshots
    ADD CONSTRAINT tax_computation_snapshots_regime_check
    CHECK (regime IN ('new', 'old', 'normal', '115BAA', '115BAB', 'firm', 'llp'));
