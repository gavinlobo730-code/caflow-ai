-- Migration 865: an asset brought over part-way through a financial year keeps what it had accumulated when that year opened (POST-B-219).
--
-- WHY. A reducing balance is one annual figure off the year's OPENING written-down value (Companies Act 2013 Schedule II), each month taking
-- its share. An opening position could therefore only be a 31 March (migration 456). A position inside a year is now taken where the file also
-- gives the year's opening figure. That figure goes to `depreciation_fy_start_accum_paise` (migration 239), which moves on when the next year
-- is posted. When months are then taken back across that 1 April it has to come back, and for the months charged in the client's OLD books
-- there is no entry here to work it out from. So the figure as stated is kept beside the position it belongs to and never moves.
--
-- NULLABLE, NO BACKFILL. Every opening asset on file was stated as at a 31 March, whose own year needs no such figure; every other asset has
-- no opening position. NULL is true of all of them.
--
-- ADDITIVE. One column and one check that no existing row can fail (the column is NULL on every one). No grant changes: `authenticated` holds
-- SELECT only on this table (migrations 166 and 245). Rollback file beside it.

BEGIN;

ALTER TABLE public.fixed_assets
  ADD COLUMN IF NOT EXISTS opening_year_accumulated_paise BIGINT;

ALTER TABLE public.fixed_assets
  DROP CONSTRAINT IF EXISTS fixed_assets_opening_year_accumulated_belongs_to_a_position;
ALTER TABLE public.fixed_assets
  ADD CONSTRAINT fixed_assets_opening_year_accumulated_belongs_to_a_position
  CHECK (opening_year_accumulated_paise IS NULL
         OR (opening_year_accumulated_paise >= 0 AND opening_position_date IS NOT NULL));

COMMENT ON COLUMN public.fixed_assets.opening_year_accumulated_paise IS
  'POST-B-219. For an asset brought over as at a month end inside a financial year: the depreciation it had accumulated when that year opened '
  '(1 April), as the client''s previous books had it. NULL = brought over as at a 31 March, or not brought over. Stated once and never moved; '
  'depreciation_fy_start_accum_paise is the working copy that moves on with each year. Migration 865.';

COMMIT;
