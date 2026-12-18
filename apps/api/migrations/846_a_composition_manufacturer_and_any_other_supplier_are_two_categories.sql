-- Migration 846: a composition manufacturer and any other composition supplier are two categories (POST-A-742).
--
-- WHY
--   Rule 7 of the CGST Rules, as substituted by Notification 50/2020-Central Tax from 1 April 2020 (stored under
--   docs/compliance/sources/gst-notifications/, read 17-12-2026 and again 18-12-2026), charges composition tax at "half per cent.
--   of the turnover in the State" for "Manufacturers, other than manufacturers of such goods as may be notified" (row 1) and at
--   "half per cent. of the turnover of taxable supplies of goods and services in the State" for "Any other supplier eligible for
--   composition levy under sub-sections (1) and (2) of section 10" (row 3). The same rate on two different bases: a trader's exempt
--   sales bear no composition tax, a manufacturer's do. FORM GST CMP-02 and CMP-04 as substituted by Notification 05/2026-Central
--   Tax (paras 25 and 26) list the two as categories B(i) and B(iii).
--   Migration 420 held one value, 'manufacturer_trader', for both, so CMP-08 charged a trader on its whole turnover.
--
-- WHAT THIS DOES
--   Both columns that hold the category (clients for the primary registration, client_gst_registrations for an additional one)
--   take two more values: 'manufacturer' (row 1) and 'other_supplier' (row 3). 'manufacturer_trader' stays accepted, so a row
--   holding it is not refused and its meaning is not guessed: the code that ships after this migration stops offering it and asks
--   the CA to choose. Production holds no row with any category today (read 18-12-2026), so nothing existing changes.
--   Additive; the code that writes the new values ships after this has applied.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_composition_category_check;
ALTER TABLE public.clients
    ADD CONSTRAINT clients_composition_category_check CHECK (composition_category IS NULL OR composition_category IN (
        'manufacturer_trader', 'manufacturer', 'other_supplier', 'restaurant', 'other_services'));

ALTER TABLE public.client_gst_registrations DROP CONSTRAINT IF EXISTS client_gst_registrations_composition_category_check;
ALTER TABLE public.client_gst_registrations
    ADD CONSTRAINT client_gst_registrations_composition_category_check CHECK (composition_category IS NULL OR composition_category IN (
        'manufacturer_trader', 'manufacturer', 'other_supplier', 'restaurant', 'other_services'));

COMMENT ON COLUMN public.clients.composition_category IS
    'Which row of CGST Rule 7 a composition registration pays under: manufacturer (row 1, on the turnover in the State), '
    'other_supplier (row 3, on the turnover of taxable supplies), restaurant (row 2), other_services (row 4, s.10(2A)). '
    'NULL: not recorded, never "the lowest rate". manufacturer_trader is the single value migration 420 held for rows 1 and 3, '
    'accepted but no longer offered (migration 846). domain/gst/composition.py is the authority.';

COMMENT ON COLUMN public.client_gst_registrations.composition_category IS
    'The same fact as clients.composition_category, for an ADDITIONAL registration (migration 846).';

COMMIT;
