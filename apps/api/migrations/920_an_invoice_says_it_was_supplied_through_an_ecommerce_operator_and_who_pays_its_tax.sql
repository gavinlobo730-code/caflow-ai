-- Migration 920: an invoice says it was supplied through an e-commerce operator, and who pays its tax (POST-B-094).
--
-- WHAT WAS MISSING
--
-- Three different supplies are made through an electronic commerce operator, and nothing on an invoice told any of them from an ordinary sale:
--   * the operator COLLECTS tax at source and the supplier pays the tax as always (CGST Act s.52). It stays in its own table of GSTR-1 and
--     its operator is named in Table 14(a).
--   * the operator PAYS the tax in the supplier's place (s.9(5): passenger transport, lodging, house-keeping, restaurant service, delivery
--     service, as Notification 17/2017-Central Tax (Rate) and its amendments list them). For the supplier it is in GSTR-1 Table 14(b) and
--     GSTR-3B Table 3.1.1(ii) and in no other row of either.
--   * the client IS the operator of the second kind and pays the tax "as if he is the supplier". It is in GSTR-1 Table 15 and GSTR-3B Table
--     3.1.1(i), and its tax is paid in cash (Circular 167/23/2021-GST).
-- So both rows of Table 3.1.1 were a nil the CA was told to correct by hand, and such a sale was declared in Table 3.1(a).
--
-- WHAT THIS DOES
--
-- Two nullable columns on the sales invoice. NULL is an ordinary sale, which is what every invoice in the table is.
--   ecommerce_supply    operator_collects_tcs | operator_pays_tax | client_is_operator
--   ecommerce_gstin     the OPERATOR's GSTIN for the first two; the SUPPLIER's for the third, and NULL there is a supplier who is not registered,
--                       which Table 15 has a row for
-- A credit or debit note takes both from the invoice it adjusts, as it takes the rest of its classification (s.34), so the note tables get none.
-- No existing row changes. The table stays written by the API only.

BEGIN;

ALTER TABLE public.client_sales_invoices
  ADD COLUMN IF NOT EXISTS ecommerce_supply TEXT,
  ADD COLUMN IF NOT EXISTS ecommerce_gstin  TEXT;

ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_ecommerce_supply_is_one_of_three;
ALTER TABLE public.client_sales_invoices ADD CONSTRAINT client_sales_invoices_ecommerce_supply_is_one_of_three CHECK (
  ecommerce_supply IS NULL OR ecommerce_supply IN ('operator_collects_tcs', 'operator_pays_tax', 'client_is_operator')) NOT VALID;
ALTER TABLE public.client_sales_invoices VALIDATE CONSTRAINT client_sales_invoices_ecommerce_supply_is_one_of_three;

ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_an_operator_is_named_by_its_gstin;
ALTER TABLE public.client_sales_invoices ADD CONSTRAINT client_sales_invoices_an_operator_is_named_by_its_gstin CHECK (
  CASE WHEN ecommerce_supply IS NULL THEN ecommerce_gstin IS NULL
       WHEN ecommerce_supply = 'client_is_operator' THEN ecommerce_gstin IS NULL OR ecommerce_gstin ~ '^[0-9A-Z]{15}$'
       ELSE ecommerce_gstin IS NOT NULL AND ecommerce_gstin ~ '^[0-9A-Z]{15}$' END) NOT VALID;
ALTER TABLE public.client_sales_invoices VALIDATE CONSTRAINT client_sales_invoices_an_operator_is_named_by_its_gstin;

COMMENT ON COLUMN public.client_sales_invoices.ecommerce_supply IS
  'POST-B-094, migration 920. A supply through an e-commerce operator, and who pays its tax: operator_collects_tcs (CGST s.52, the supplier pays), '
  'operator_pays_tax (s.9(5), the operator pays), client_is_operator (s.9(5), this client is the operator). NULL: an ordinary supply.';
COMMENT ON COLUMN public.client_sales_invoices.ecommerce_gstin IS
  'POST-B-094, migration 920. The operator''s GSTIN; where the client is the operator, the supplier''s, and NULL there is an unregistered supplier.';

COMMIT;
