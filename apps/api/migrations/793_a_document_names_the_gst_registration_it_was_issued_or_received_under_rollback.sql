-- Rollback of migration 793: the documents stop naming their GST registration (POST-B-091). What was recorded is lost, and the API
-- code that writes or reads the column must be rolled back first.
BEGIN;

DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.client_sales_invoices;
DROP INDEX IF EXISTS public.idx_client_sales_invoices_registration;
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_registration_gstin_shape;
ALTER TABLE public.client_sales_invoices DROP COLUMN IF EXISTS registration_gstin;

DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.credit_notes;
DROP INDEX IF EXISTS public.idx_credit_notes_registration;
ALTER TABLE public.credit_notes DROP CONSTRAINT IF EXISTS credit_notes_registration_gstin_shape;
ALTER TABLE public.credit_notes DROP COLUMN IF EXISTS registration_gstin;

DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.sales_debit_notes;
DROP INDEX IF EXISTS public.idx_sales_debit_notes_registration;
ALTER TABLE public.sales_debit_notes DROP CONSTRAINT IF EXISTS sales_debit_notes_registration_gstin_shape;
ALTER TABLE public.sales_debit_notes DROP COLUMN IF EXISTS registration_gstin;

DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.receipts;
DROP INDEX IF EXISTS public.idx_receipts_registration;
ALTER TABLE public.receipts DROP CONSTRAINT IF EXISTS receipts_registration_gstin_shape;
ALTER TABLE public.receipts DROP COLUMN IF EXISTS registration_gstin;

DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.purchase_bills;
DROP INDEX IF EXISTS public.idx_purchase_bills_registration;
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_registration_gstin_shape;
ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS registration_gstin;

DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.purchase_credit_notes;
DROP INDEX IF EXISTS public.idx_purchase_credit_notes_registration;
ALTER TABLE public.purchase_credit_notes DROP CONSTRAINT IF EXISTS purchase_credit_notes_registration_gstin_shape;
ALTER TABLE public.purchase_credit_notes DROP COLUMN IF EXISTS registration_gstin;

DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.debit_notes;
DROP INDEX IF EXISTS public.idx_debit_notes_registration;
ALTER TABLE public.debit_notes DROP CONSTRAINT IF EXISTS debit_notes_registration_gstin_shape;
ALTER TABLE public.debit_notes DROP COLUMN IF EXISTS registration_gstin;

DROP FUNCTION IF EXISTS public.a_document_names_one_of_its_clients_registrations();

COMMIT;
