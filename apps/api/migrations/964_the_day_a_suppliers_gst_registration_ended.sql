-- Migration 964: the day a supplier's GST registration ended (POST-B-109).
--
-- WHAT IS WRONG TODAY
--   CGST Act section 31(3)(f) makes a client issue its own invoice for a reverse-charge supply from a supplier "who is not registered on the date of
--   receipt". The product reads a GSTIN as a registration for ever, so a supplier whose registration was cancelled is told to be registered, no
--   self-invoice is asked for, and the credit of the tax has no document behind it.
--
-- WHAT THIS DOES
--   Adds `vendors.gst_registration_ended_on`, NULL for "nobody recorded an end", with no default. A supply received on or after it is one from a supplier
--   who is not registered. The product asks no portal: the CA reads the day off the portal's taxpayer search and records it.
--
-- NO EXISTING ROW CHANGES. Reversible: 964_..._rollback.sql, which refuses while a supplier holds a day.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.vendors ADD COLUMN IF NOT EXISTS gst_registration_ended_on date;

COMMENT ON COLUMN public.vendors.gst_registration_ended_on IS
  'The day this supplier''s GST registration ended, read off the GST portal by the CA. From that day a supply is from a person who is not registered '
  '(CGST Act s.31(3)(f), s.32(1)), whatever gstin and gst_registration_status hold. NULL = no end recorded. domain/gst/rcm_documents.registration_of.';

COMMIT;
