-- Rollback of migration 930. Where each invoice's goods went is lost with the columns; the invoices stay.
BEGIN;
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_destination_is_another_country;
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_delivery_address_is_words;
ALTER TABLE public.client_sales_invoices DROP COLUMN IF EXISTS destination_country, DROP COLUMN IF EXISTS delivery_address;
COMMIT;
