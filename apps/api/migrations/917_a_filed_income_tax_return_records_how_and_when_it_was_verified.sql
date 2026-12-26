-- Migration 917: a filed income-tax return records how and when it was verified (POST-A-908).
--
-- WHAT WAS WRONG
--
-- A return uploaded without a digital signature is not finished: it is verified afterwards, electronically or by a signed ITR-V that
-- reaches the Centralised Processing Centre. Notification 5 of 2022 of the CBDT's Directorate of Systems gives thirty days from
-- transmitting the data, and Notification 2 of 2024 says what follows. Verified later, the return counts as furnished on the day it
-- was verified, with every consequence of a late return; never verified, it is invalid. `itr_filings` recorded the acknowledgement and
-- the date and nothing about the verification, so a return nobody verified looked exactly like one that was done.
--
-- WHAT THIS DOES
--
-- Two columns, both or neither: how the return was verified, and the day that counts (the day of the e-verification, the day the ITR-V
-- reached CPC, or the day of filing for a return uploaded under a digital signature). NULL is "not recorded", never "not verified". Only a
-- return recorded as filed may carry them, and the day is never before the day it was filed. No existing row changes.
--
-- PRODUCTION HOLDS TWO OLDER COLUMNS no migration created and nothing reads (`itr_v_received`, `itr_v_date`). They are left as they are:
-- they cannot say how a return was verified, and one of them is NOT NULL with a default of false, which would say "no" of every return.

BEGIN;

ALTER TABLE public.itr_filings
  ADD COLUMN IF NOT EXISTS verified_how TEXT,
  ADD COLUMN IF NOT EXISTS verified_on  DATE;

ALTER TABLE public.itr_filings DROP CONSTRAINT IF EXISTS itr_filings_verification_is_whole;
ALTER TABLE public.itr_filings ADD CONSTRAINT itr_filings_verification_is_whole CHECK (
  (verified_how IS NULL AND verified_on IS NULL)
  OR (coalesce(verified_how IN ('electronic', 'itr_v', 'digital_signature'), false)
      AND verified_on IS NOT NULL
      AND status = 'filed'
      AND filing_date IS NOT NULL
      AND verified_on >= filing_date
      AND (verified_how <> 'digital_signature' OR verified_on = filing_date))) NOT VALID;
ALTER TABLE public.itr_filings VALIDATE CONSTRAINT itr_filings_verification_is_whole;

COMMENT ON COLUMN public.itr_filings.verified_how IS
  'POST-A-908, migration 917. How the filed return was verified: electronic (e-verification), itr_v (a signed ITR-V received at CPC) or '
  'digital_signature (uploaded under one, so nothing was left to do). NULL: not recorded here, which is not the same as not verified.';
COMMENT ON COLUMN public.itr_filings.verified_on IS
  'POST-A-908, migration 917. The day that counts for the thirty days (Notification 5/2022 with DGIT(Systems) Notification 2/2024): the '
  'day it was e-verified, or the day the ITR-V reached CPC. The filing date for a return uploaded under a digital signature.';

COMMIT;
