-- Migration 940: a client may be recorded as one of the employers who pay provident fund at ten per cent. (POST-A-933)
--
-- Section 16(1)(a) of the Code on Social Security, 2020 puts both contributions at ten per cent. of the wages, and S.O. 3582(E) of 1 July 2026
-- (docs/compliance/sources/labour-codes/epf-contribution-rate-so-3582e-2026-07-01.txt), deemed in force from 21 November 2025, makes it twelve for every
-- establishment except those its paragraph 2 names. Payroll knew only twelve, so a client on that list had 2 per cent. of wages too much taken from its
-- staff and paid as much too much itself.
--
-- THREE COLUMNS ON THE CLIENT'S PAYROLL SETTINGS, and no row changes: NULL is "not one of them", which is twelve, what every client was worked at.
--   pf_reduced_class  which entry of paragraph 2 the client is
--   pf_reduced_from   the first salary month at ten (its first day): not before December 2025, the first whole month after the notification's own day
--   pf_reduced_to     the last one, or NULL until it is ended
-- The class and its first month come together, and the last month only with them.
--
-- WHO MAY TOUCH IT: the table is the API's alone since migration 549 (no signed-in session holds a privilege on it); a new column takes the table's grants.
BEGIN;

ALTER TABLE public.client_payroll_settings
  ADD COLUMN IF NOT EXISTS pf_reduced_class TEXT,
  ADD COLUMN IF NOT EXISTS pf_reduced_from DATE,
  ADD COLUMN IF NOT EXISTS pf_reduced_to DATE;

ALTER TABLE public.client_payroll_settings DROP CONSTRAINT IF EXISTS client_payroll_settings_pf_reduced_check;
ALTER TABLE public.client_payroll_settings ADD CONSTRAINT client_payroll_settings_pf_reduced_check CHECK (
  CASE WHEN pf_reduced_class IS NULL THEN pf_reduced_from IS NULL AND pf_reduced_to IS NULL
       ELSE pf_reduced_class IN ('approved_plan', 'jute', 'beedi', 'brick', 'coir', 'guar_gum')
            AND pf_reduced_from IS NOT NULL AND pf_reduced_from >= DATE '2025-12-01' AND EXTRACT(DAY FROM pf_reduced_from) = 1
            AND (pf_reduced_to IS NULL OR (pf_reduced_to >= pf_reduced_from AND EXTRACT(DAY FROM pf_reduced_to) = 1)) END);

COMMENT ON COLUMN public.client_payroll_settings.pf_reduced_class IS
  'Which entry of paragraph 2 of S.O. 3582(E) of 01-07-2026 the client is, so its provident fund contributions are 10 per cent. and not 12. NULL = none, '
  'which is 12. Migration 940, POST-A-933.';

COMMIT;
