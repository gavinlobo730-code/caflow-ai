-- Rolls back migration 988. Refuses once something was sent: the row is the only record of it.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.trade_document_deliveries) THEN
    RAISE EXCEPTION 'migration 988 is not rolled back: documents were sent and are recorded';
  END IF;
EXCEPTION WHEN undefined_table THEN NULL;
END $$;
DROP TABLE IF EXISTS public.trade_document_deliveries;
COMMIT;
