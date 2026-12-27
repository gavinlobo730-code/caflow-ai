-- 942: three facts about a non-resident supplier that the statement of payments to non-residents asks and nothing records (POST-B-132).
--
-- THE GAP
--
-- Form 27Q (Form 144 from FY 2026-27) asks of every payee what kind of person they are, from the Department's own list of ten; whether they opted out
-- of the new tax regime (section 202(1), section 115BAC(1A) before); and whether the amount paid was grossed up (section 393(10), section 195A before).
-- The supplier's record answers the first only where their PAN or the class recorded for the surcharge says it, and the other two never.
--
-- WHAT THIS DOES
--
--   tds_statement_status       1 to 10, the list's own numbers. NULL: read from the PAN and the class, and asked where they leave it open.
--   tds_opts_out_of_new_regime NULL: nobody has said.
--   tds_grossed_up             NULL: nobody has said.
--
-- No existing row changes: every supplier starts with nothing recorded, and the statement's file names each one it still has to ask about.

BEGIN;

ALTER TABLE public.vendors
  ADD COLUMN IF NOT EXISTS tds_statement_status SMALLINT,
  ADD COLUMN IF NOT EXISTS tds_opts_out_of_new_regime BOOLEAN,
  ADD COLUMN IF NOT EXISTS tds_grossed_up BOOLEAN;

ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_tds_statement_status_check;
ALTER TABLE public.vendors ADD CONSTRAINT vendors_tds_statement_status_check
  CHECK (tds_statement_status IS NULL OR tds_statement_status BETWEEN 1 AND 10);

COMMENT ON COLUMN public.vendors.tds_statement_status IS
  'What kind of person a non-resident supplier is, by the number Form 144''s Annexure 8 (27Q''s Annexure 11) gives it. NULL: not said (migration 942).';
COMMENT ON COLUMN public.vendors.tds_opts_out_of_new_regime IS
  'Whether a non-resident supplier opted out of the new tax regime, as Form 144 asks. NULL: not said (migration 942).';
COMMENT ON COLUMN public.vendors.tds_grossed_up IS
  'Whether what this supplier is paid was grossed up because the client bears the tax, as Form 144 asks. NULL: not said (migration 942).';

COMMIT;
