-- Rollback of migration 917. The verifications recorded are lost; the acknowledgement and the filing date stay.
BEGIN;
ALTER TABLE public.itr_filings DROP CONSTRAINT IF EXISTS itr_filings_verification_is_whole;
ALTER TABLE public.itr_filings DROP COLUMN IF EXISTS verified_how, DROP COLUMN IF EXISTS verified_on;
COMMIT;
