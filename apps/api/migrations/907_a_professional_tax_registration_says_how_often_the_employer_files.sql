-- Migration 907: a professional tax registration says how often the employer files its return (POST-A-883, POST-B-152).
--
-- WHY. Maharashtra's rule 11 has two kinds of filer, and their due dates are months apart. Under rule 11(3) of the Maharashtra State Tax on
-- Professions, Trades, Callings and Employments Rules, 1975, as amended on 28-02-2026 (docs/compliance/sources/state-professional-tax/):
-- an employer whose liability for the previous year was Rs 1,00,000 or more files, and pays, by the 15th of every month; one whose
-- liability was below that files and pays once, by 15 March. Which one a client is depends on last year's liability, which the product does
-- not hold for a client that joined it this year, and the department shows it on the registration's own profile. So the CA records it. Most
-- small employers file yearly, so a default either way would put twelve dates that do not exist, or one that is months late, on a calendar.
--
-- WHAT. Two nullable columns on client_pt_registrations.
--   * return_frequency: 'monthly' or 'annual'. NULL = nobody said, and the calendar says so and gives no date.
--   * return_frequency_fy: the financial year it was recorded for ('2026-27'). The test is last year's liability, so it is asked again
--     each year; an answer for another year is never carried forward.
-- Both or neither. No code reads them until the change that ships after this one. The table is written by the API only (migration 519).

ALTER TABLE public.client_pt_registrations
  ADD COLUMN IF NOT EXISTS return_frequency TEXT,
  ADD COLUMN IF NOT EXISTS return_frequency_fy TEXT;

ALTER TABLE public.client_pt_registrations DROP CONSTRAINT IF EXISTS client_pt_registrations_return_frequency_check;
ALTER TABLE public.client_pt_registrations ADD CONSTRAINT client_pt_registrations_return_frequency_check
  CHECK ((return_frequency IS NULL AND return_frequency_fy IS NULL)
         OR (return_frequency IS NOT NULL AND return_frequency IN ('monthly', 'annual')
             AND return_frequency_fy IS NOT NULL AND return_frequency_fy ~ '^20[0-9]{2}-[0-9]{2}$'));

COMMENT ON COLUMN public.client_pt_registrations.return_frequency IS
  'How often this employer files its professional tax return, as the CA read it: monthly or annual. NULL = nobody said. Migration 907, '
  'POST-A-883.';
COMMENT ON COLUMN public.client_pt_registrations.return_frequency_fy IS
  'The financial year return_frequency was recorded for. The test is the previous year''s liability, so it is asked again each year. '
  'Migration 907, POST-A-883.';
