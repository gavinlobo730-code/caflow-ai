-- Rollback of migration 818: gives gstr3b_returns its seventeen per-head columns back (NOT NULL DEFAULT 0, as migration 036 made
-- them, so every row reads zero again) and firms its gst_number column with migration 003's shape CHECK (empty for every firm).
-- WHAT IT CANNOT UNDO: the values those columns held (zeros in production on 8-12-2026, and gst_number duplicated gstin), and
-- the three tables, which only a database built from the migrations ever had (nothing used them; re-applying the CREATE TABLE
-- statements of migration 067 would bring them back).
SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.gstr3b_returns
  ADD COLUMN IF NOT EXISTS outward_taxable_igst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS outward_taxable_cgst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS outward_taxable_sgst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS outward_zero_rated_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS outward_nil_exempt_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS rcm_igst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS rcm_cgst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS rcm_sgst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS itc_igst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS itc_cgst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS itc_sgst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS itc_book_igst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS itc_book_cgst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS itc_book_sgst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS itc_2a_igst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS itc_2a_cgst_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS itc_2a_sgst_paise BIGINT NOT NULL DEFAULT 0;

ALTER TABLE public.firms
  ADD COLUMN IF NOT EXISTS gst_number TEXT
    CONSTRAINT firms_gst_number_check
    CHECK (gst_number ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$' OR gst_number IS NULL);
