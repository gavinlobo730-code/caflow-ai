-- Rollback of migration 803. Refused while an extension is recorded: dropping the list would leave obligations on a date nothing
-- names any more. With the list empty, nothing carries an extension, so the columns and the function go with it.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.due_date_extensions') IS NOT NULL AND EXISTS (SELECT 1 FROM public.due_date_extensions) THEN
        RAISE EXCEPTION 'rollback of migration 803 refused: due_date_extensions holds extensions';
    END IF;
END $$;

DROP FUNCTION IF EXISTS public.apply_due_date_extensions(text, uuid, uuid);
ALTER TABLE public.compliance_records DROP CONSTRAINT IF EXISTS compliance_records_extension_keeps_the_rules_date;
DROP INDEX IF EXISTS public.idx_compliance_records_extension;
ALTER TABLE public.compliance_records DROP COLUMN IF EXISTS due_date_extension_id;
ALTER TABLE public.compliance_records DROP COLUMN IF EXISTS statutory_due_date;
DROP TABLE IF EXISTS public.due_date_extensions;

COMMIT;
