-- Migration 921: a government notice holds what an income-tax notice says (POST-B-123, the owner's decision of 14 December 2026).
--
-- WHAT WAS MISSING
--
-- Two registers of notices. `government_notices` (052, 158) is read by the health score, the risk register and the client's compliance screen.
-- `it_notices` (035) is typed on the income-tax notices screen and read by nothing else, so a scrutiny notice a CA entered there never reached a
-- client's health or any deadline. The owner chose one register, and it is `government_notices`. An income-tax notice says six things it has no
-- column for.
--
-- WHAT THIS DOES
--
-- Six nullable columns, NULL being "not recorded", and one constraint on a column that had none.
--   section                 the section the notice is under, as the CA picks it: 143(1), 148A, 156 ...
--   assessment_year         the year it is about (an assessment year to 2026-27, a tax year after)
--   received_on             the day it reached the client, which is not the day it was issued (issue_date)
--   amount_demanded_paise   what it demands, in paise
--   notice_storage_path     the notice itself, in the client's folder of the document store
--   response_storage_path   the reply to it, in the same folder
-- `status` was free text with four words in a comment. The CHECK holds those four and 'appeal', which only the other register could say.
--
-- Nothing reads these columns yet: the code that does is the next change, and `it_notices` stays as it is until that code is live. Production holds
-- no row in either table (read 27 December 2026), so there is nothing to move.

BEGIN;

ALTER TABLE public.government_notices
  ADD COLUMN IF NOT EXISTS section               TEXT,
  ADD COLUMN IF NOT EXISTS assessment_year       TEXT,
  ADD COLUMN IF NOT EXISTS received_on           DATE,
  ADD COLUMN IF NOT EXISTS amount_demanded_paise BIGINT,
  ADD COLUMN IF NOT EXISTS notice_storage_path   TEXT,
  ADD COLUMN IF NOT EXISTS response_storage_path TEXT;

ALTER TABLE public.government_notices DROP CONSTRAINT IF EXISTS government_notices_amount_demanded_is_not_negative;
ALTER TABLE public.government_notices ADD CONSTRAINT government_notices_amount_demanded_is_not_negative CHECK (
  amount_demanded_paise IS NULL OR amount_demanded_paise >= 0) NOT VALID;
ALTER TABLE public.government_notices VALIDATE CONSTRAINT government_notices_amount_demanded_is_not_negative;

ALTER TABLE public.government_notices DROP CONSTRAINT IF EXISTS government_notices_status_check;
ALTER TABLE public.government_notices ADD CONSTRAINT government_notices_status_check CHECK (
  status IN ('open', 'in_progress', 'responded', 'closed', 'appeal')) NOT VALID;
ALTER TABLE public.government_notices VALIDATE CONSTRAINT government_notices_status_check;

COMMENT ON COLUMN public.government_notices.section IS 'POST-B-123, migration 921. The section an income-tax notice is under, e.g. 143(1). NULL: not recorded.';
COMMENT ON COLUMN public.government_notices.assessment_year IS 'POST-B-123, migration 921. The year an income-tax notice is about. NULL: not recorded.';
COMMENT ON COLUMN public.government_notices.received_on IS 'POST-B-123, migration 921. The day the notice reached the client; issue_date is the day it was issued. NULL: not recorded.';
COMMENT ON COLUMN public.government_notices.amount_demanded_paise IS 'POST-B-123, migration 921. What the notice demands, in paise. NULL: not recorded, which is not nil.';
COMMENT ON COLUMN public.government_notices.notice_storage_path IS 'POST-B-123, migration 921. The notice''s own file in the document store, under the client''s folder.';
COMMENT ON COLUMN public.government_notices.response_storage_path IS 'POST-B-123, migration 921. The reply''s file in the document store, under the client''s folder.';

COMMIT;
