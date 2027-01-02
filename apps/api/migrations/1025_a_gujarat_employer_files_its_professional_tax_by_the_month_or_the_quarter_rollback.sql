-- Rollback of 1025. It refuses while a registration says 'quarterly', because the older check would not hold it: export
-- client_pt_registrations(id, return_frequency, return_frequency_fy) WHERE return_frequency = 'quarterly', clear them, and run this again.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.client_pt_registrations WHERE return_frequency = 'quarterly') THEN
    RAISE EXCEPTION '1025 rollback refused: a professional tax registration is recorded as quarterly.';
  END IF;
END $$;

ALTER TABLE public.client_pt_registrations DROP CONSTRAINT IF EXISTS client_pt_registrations_return_frequency_check;
ALTER TABLE public.client_pt_registrations ADD CONSTRAINT client_pt_registrations_return_frequency_check
  CHECK ((return_frequency IS NULL AND return_frequency_fy IS NULL)
         OR (return_frequency IS NOT NULL AND return_frequency IN ('monthly', 'annual')
             AND return_frequency_fy IS NOT NULL AND return_frequency_fy ~ '^20[0-9]{2}-[0-9]{2}$'));
