-- Rollback of migration 846. It refuses while any row holds 'manufacturer' or 'other_supplier': set those back to NULL (not
-- recorded) first, because a narrower check cannot be added over rows it would refuse, and folding them into the old single
-- value would be a guess.

BEGIN;

ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_composition_category_check;
ALTER TABLE public.clients
    ADD CONSTRAINT clients_composition_category_check CHECK (composition_category IS NULL OR composition_category IN (
        'manufacturer_trader', 'restaurant', 'other_services'));

ALTER TABLE public.client_gst_registrations DROP CONSTRAINT IF EXISTS client_gst_registrations_composition_category_check;
ALTER TABLE public.client_gst_registrations
    ADD CONSTRAINT client_gst_registrations_composition_category_check CHECK (composition_category IS NULL OR composition_category IN (
        'manufacturer_trader', 'restaurant', 'other_services'));

COMMENT ON COLUMN public.clients.composition_category IS
  'Which s.10 rate this composition dealer pays — NULL means unrecorded, not '
  '"the lowest rate": manufacturer/trader (1%), restaurant (5%, first proviso '
  'to s.10(1)) and other service provider (6%, s.10(2A)) are different rates '
  'on the same turnover and neither direction of guessing is safe. Meaningless '
  'unless gst_registration_type = ''composition''; not CHECKed against it '
  'because the door that records the type and the door that records the '
  'category may be filled in on different visits. domain/gst/composition.py '
  'is the authority. GST-25, migration 420.';

COMMENT ON COLUMN public.client_gst_registrations.composition_category IS
  'The same fact as clients.composition_category, for an ADDITIONAL '
  'registration whose own registration_type is ''composition'' rather than '
  'the client''s primary. GST-25, migration 420.';

COMMIT;
