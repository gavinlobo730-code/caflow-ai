-- Migration 930: a sales invoice says where the goods go: its address of delivery and, for an export, the country of destination (POST-A-920).
--
-- WHAT WAS MISSING
--
-- CGST Rule 46's proviso on exports wants an export invoice to carry "address of delivery" and "name of the country of destination" in place of the State. Clauses (e) and
-- (f) want the address of delivery where the buyer is not registered, and clause (o) wherever it is different from the place of supply. No column held either, so the
-- printed invoice named them as not recorded and nobody could record them.
--
-- WHAT THIS DOES
--
-- Two nullable columns on the sales invoice. NULL is "not recorded", which is what every invoice in the table is.
--   delivery_address      as typed, up to 500 characters, never blank
--   destination_country   two letters, the e-invoice portal's own country code, and never India
-- A credit or debit note reads the address from the invoice it corrects, so the note tables get none. No existing row changes. The table stays written by the API only.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.client_sales_invoices
  ADD COLUMN IF NOT EXISTS delivery_address    TEXT,
  ADD COLUMN IF NOT EXISTS destination_country TEXT;

ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_delivery_address_is_words;
ALTER TABLE public.client_sales_invoices ADD CONSTRAINT client_sales_invoices_delivery_address_is_words CHECK (
  delivery_address IS NULL OR char_length(btrim(delivery_address)) BETWEEN 1 AND 500) NOT VALID;
ALTER TABLE public.client_sales_invoices VALIDATE CONSTRAINT client_sales_invoices_delivery_address_is_words;

ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_destination_is_another_country;
ALTER TABLE public.client_sales_invoices ADD CONSTRAINT client_sales_invoices_destination_is_another_country CHECK (
  destination_country IS NULL OR (destination_country ~ '^[A-Z]{2}$' AND destination_country <> 'IN')) NOT VALID;
ALTER TABLE public.client_sales_invoices VALIDATE CONSTRAINT client_sales_invoices_destination_is_another_country;

COMMENT ON COLUMN public.client_sales_invoices.delivery_address IS
  'POST-A-920, migration 930. Where the goods are delivered (CGST Rule 46(e), (f), (o) and the proviso on exports). NULL: not recorded.';
COMMENT ON COLUMN public.client_sales_invoices.destination_country IS
  'POST-A-920, migration 930. The country an export goes to, as the e-invoice portal''s two-letter code (CGST Rule 46, the proviso on exports). NULL: not recorded.';

COMMIT;
