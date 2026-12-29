-- Rolls back migration 986. Loses what was said of each company since.
BEGIN;
DROP TABLE IF EXISTS public.xbrl_filing_classes;
COMMIT;
