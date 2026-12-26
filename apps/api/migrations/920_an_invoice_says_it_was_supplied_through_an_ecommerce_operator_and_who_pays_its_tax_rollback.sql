-- Rollback of migration 920. Which invoices went through an operator is lost with the columns; the invoices stay.
BEGIN;
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_an_operator_is_named_by_its_gstin;
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_ecommerce_supply_is_one_of_three;
ALTER TABLE public.client_sales_invoices DROP COLUMN IF EXISTS ecommerce_gstin, DROP COLUMN IF EXISTS ecommerce_supply;
COMMIT;
