-- Migration 818: the schema nothing uses is dropped: three tables, seventeen per-head columns of the GSTR-3B record and the firm's
-- old GST number column (POST-B-305, POST-B-309, POST-B-315).
--
-- WHAT WAS WRONG
--   * notes_to_accounts, year_end_checklists and year_end_reviews (migration 067) exist only on a database built from the
--     migrations: production never had them (read again on 8-12-2026), migration 252 repointed the code at year_end_notes and
--     year_end_review_events, and nothing in apps/api or apps/web names them. A fresh environment carried three empty tables
--     production does not have.
--   * gstr3b_returns carries seventeen per-head columns from migration 036 (outward taxable, zero-rated and nil-exempt; ITC, book
--     ITC and 2A ITC by head; reverse charge by head), NOT NULL DEFAULT 0. Nothing reads them (the return is read from
--     payload_json, which the GSTR-9 builder also uses), the server's save never wrote them, and the browser's save stopped
--     writing the last of them in the change before this one. All 13 returns in production held zeros there on 8-12-2026, so a
--     reader that found them got a confident nil on an annual-return-grade figure.
--   * firms.gst_number (migration 003) was the firm's GSTIN before gstin; migration 399 back-filled gstin from it, the fallback
--     that read it was removed in the change before this one, and on 8-12-2026 production held no firm whose GSTIN was only in
--     it and none where the two differed.
--
-- WHAT THIS DOES
--   Drops the three tables (a no-op in production) and the eighteen columns. The CHECK constraint on gst_number goes with its
--   column. No view, rule or constraint in production depends on any of the gstr3b_returns columns (pg_depend, 8-12-2026).
--
-- WHAT IT DOES NOT DO
--   It touches no column anything reads: net_igst_paise, net_cgst_paise and net_sgst_paise, the credit-ledger columns, the cash
--   and reverse-charge cash figures and payload_json stay.
SELECT set_config('lock_timeout', '15s', true);

DROP TABLE IF EXISTS public.notes_to_accounts, public.year_end_checklists, public.year_end_reviews;

ALTER TABLE public.gstr3b_returns
  DROP COLUMN IF EXISTS outward_taxable_igst_paise,
  DROP COLUMN IF EXISTS outward_taxable_cgst_paise,
  DROP COLUMN IF EXISTS outward_taxable_sgst_paise,
  DROP COLUMN IF EXISTS outward_zero_rated_paise,
  DROP COLUMN IF EXISTS outward_nil_exempt_paise,
  DROP COLUMN IF EXISTS rcm_igst_paise,
  DROP COLUMN IF EXISTS rcm_cgst_paise,
  DROP COLUMN IF EXISTS rcm_sgst_paise,
  DROP COLUMN IF EXISTS itc_igst_paise,
  DROP COLUMN IF EXISTS itc_cgst_paise,
  DROP COLUMN IF EXISTS itc_sgst_paise,
  DROP COLUMN IF EXISTS itc_book_igst_paise,
  DROP COLUMN IF EXISTS itc_book_cgst_paise,
  DROP COLUMN IF EXISTS itc_book_sgst_paise,
  DROP COLUMN IF EXISTS itc_2a_igst_paise,
  DROP COLUMN IF EXISTS itc_2a_cgst_paise,
  DROP COLUMN IF EXISTS itc_2a_sgst_paise;

ALTER TABLE public.firms DROP COLUMN IF EXISTS gst_number;
