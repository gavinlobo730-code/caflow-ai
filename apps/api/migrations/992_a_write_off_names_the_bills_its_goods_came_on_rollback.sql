-- Rolls back migration 992. Refuses while a write-off says which bills its goods came on.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.stock_write_off_credits) THEN
    RAISE EXCEPTION 'migration 992 is not rolled back: a write-off names the bills its goods came on';
  END IF;
EXCEPTION WHEN undefined_table THEN NULL;
END $$;
DROP TABLE IF EXISTS public.stock_write_off_credits;
COMMIT;
