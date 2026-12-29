-- Rollback of 974. Every GSTR-1A recorded is lost; the filed GSTR-1 is untouched.
BEGIN;
DROP TABLE IF EXISTS public.gstr1a_statements;
COMMIT;
