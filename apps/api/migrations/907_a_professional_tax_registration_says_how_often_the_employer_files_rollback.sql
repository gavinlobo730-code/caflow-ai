-- Rollback for 907. Dropping the columns loses how often each employer files, which nothing else holds, so it is refused while any row says
-- it: export client_pt_registrations(id, return_frequency, return_frequency_fy) WHERE return_frequency IS NOT NULL and clear them first.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'client_pt_registrations'
             AND column_name = 'return_frequency') THEN
    IF EXISTS (SELECT 1 FROM public.client_pt_registrations WHERE return_frequency IS NOT NULL) THEN
      RAISE EXCEPTION 'rollback 907: some registrations say how often the employer files; export and clear them first';
    END IF;
  END IF;
END $$;
ALTER TABLE public.client_pt_registrations DROP CONSTRAINT IF EXISTS client_pt_registrations_return_frequency_check;
ALTER TABLE public.client_pt_registrations DROP COLUMN IF EXISTS return_frequency, DROP COLUMN IF EXISTS return_frequency_fy;
