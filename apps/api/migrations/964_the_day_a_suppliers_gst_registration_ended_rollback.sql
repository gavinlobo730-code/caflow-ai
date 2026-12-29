-- Rollback of migration 964. Refuses while a supplier holds a day, because dropping it would make a cancelled supplier read as registered again.

BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'vendors' AND column_name = 'gst_registration_ended_on') THEN
    IF (SELECT count(*) FROM public.vendors WHERE gst_registration_ended_on IS NOT NULL) > 0 THEN
      RAISE EXCEPTION 'Not rolled back: a supplier has the day its GST registration ended on record. Clear those days first.';
    END IF;
    ALTER TABLE public.vendors DROP COLUMN gst_registration_ended_on;
  END IF;
END $$;

COMMIT;
