-- Undoes 925. The papers themselves stay: only the stamp goes, and the code that reads it must be rolled back first.
BEGIN;
ALTER TABLE public.payroll_employees DROP COLUMN IF EXISTS attachments_changed_at;
COMMIT;
