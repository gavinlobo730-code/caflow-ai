-- Rolls back migration 989. Refuses while a client's own look is recorded: it is typed nowhere else.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.client_invoice_looks) THEN
    RAISE EXCEPTION 'migration 989 is not rolled back: a client''s own invoice look is recorded';
  END IF;
EXCEPTION WHEN undefined_table THEN NULL;
END $$;
DROP TABLE IF EXISTS public.client_invoice_looks;
COMMIT;
