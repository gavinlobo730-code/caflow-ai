-- Rollback of migration 979. Refused while an answer is recorded: the adjustment it prepared would lose the reason it exists. The two ledgers stay: an entry may use them.
BEGIN;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.gratuity_provisions) THEN
    RAISE EXCEPTION 'Migration 979 cannot be rolled back: a gratuity answer is recorded for a client';
  END IF;
END $$;
DROP FUNCTION IF EXISTS public.clients_with_staff_at_a_year_end(uuid, text, uuid[]);
DROP TABLE IF EXISTS public.gratuity_provisions;
COMMIT;
