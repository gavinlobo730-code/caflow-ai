-- Rollback of 865. A stated figure is lost with the column; an asset brought over inside a year keeps charging from
-- depreciation_fy_start_accum_paise until months are taken back across a 1 April.

BEGIN;

ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_opening_year_accumulated_belongs_to_a_position;
ALTER TABLE public.fixed_assets DROP COLUMN IF EXISTS opening_year_accumulated_paise;

COMMIT;
