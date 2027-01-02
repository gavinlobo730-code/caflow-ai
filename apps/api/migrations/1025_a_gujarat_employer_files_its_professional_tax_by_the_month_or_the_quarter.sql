-- 1025: a professional tax registration may say that the employer files by the QUARTER (POST-A-1005).
--
-- WHY. `client_pt_registrations.return_frequency` (migration 907) takes 'monthly' or 'annual', which are Maharashtra's two kinds of filer. Gujarat has two kinds
-- as well: an employer with 20 or more staff pays by the 15th of the next month, and one with fewer by the 15th after every three months (the Surat Municipal
-- Corporation's published answer 20, stored under docs/compliance/sources/state-professional-tax/). Which of the two a client is decides its dates, so it is asked.
--
-- WHAT. The check on the column takes 'quarterly' too. No row is changed, and no row that was allowed is refused. Which of the three words a State takes is asked
-- by the API (`compliance_engine.PT_HOW_OFTEN`).
--
-- SAFE TO RE-RUN. Roll back with the _rollback file, which refuses while a row says 'quarterly'.

ALTER TABLE public.client_pt_registrations DROP CONSTRAINT IF EXISTS client_pt_registrations_return_frequency_check;
ALTER TABLE public.client_pt_registrations ADD CONSTRAINT client_pt_registrations_return_frequency_check
  CHECK ((return_frequency IS NULL AND return_frequency_fy IS NULL)
         OR (return_frequency IS NOT NULL AND return_frequency IN ('monthly', 'quarterly', 'annual')
             AND return_frequency_fy IS NOT NULL AND return_frequency_fy ~ '^20[0-9]{2}-[0-9]{2}$'));

COMMENT ON COLUMN public.client_pt_registrations.return_frequency IS
  'How often this employer files its professional tax return, as the CA read it: monthly, quarterly or annual. NULL = nobody said. Migration 907, '
  'POST-A-883; quarterly is Gujarat''s, migration 1025, POST-A-1005.';
