-- Rollback of migration 921. What was typed in these columns goes with them; the notice stays. A notice under appeal keeps its word.
BEGIN;
ALTER TABLE public.government_notices DROP CONSTRAINT IF EXISTS government_notices_status_check;
ALTER TABLE public.government_notices DROP CONSTRAINT IF EXISTS government_notices_amount_demanded_is_not_negative;
ALTER TABLE public.government_notices
  DROP COLUMN IF EXISTS section, DROP COLUMN IF EXISTS assessment_year, DROP COLUMN IF EXISTS received_on, DROP COLUMN IF EXISTS amount_demanded_paise,
  DROP COLUMN IF EXISTS notice_storage_path, DROP COLUMN IF EXISTS response_storage_path;
COMMIT;
