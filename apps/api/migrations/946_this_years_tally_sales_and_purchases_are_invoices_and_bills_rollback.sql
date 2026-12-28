-- 946 rollback. Refuses while an invoice or a bill came in by an import: without its key the same voucher would come in twice.
BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.client_sales_invoices WHERE source_key IS NOT NULL OR tax_as_printed)
     OR EXISTS (SELECT 1 FROM public.purchase_bills WHERE source_key IS NOT NULL)
     OR EXISTS (SELECT 1 FROM public.tally_migration_items WHERE item_type IN ('sales_invoice', 'purchase_bill')) THEN
    RAISE EXCEPTION 'invoices or bills were imported; 946 is not rolled back while they are there' USING ERRCODE = 'P0001';
  END IF;
END $$;

DROP INDEX IF EXISTS public.client_sales_invoices_source_key_once;
DROP INDEX IF EXISTS public.purchase_bills_source_key_once;
ALTER TABLE public.client_sales_invoices DROP COLUMN IF EXISTS source_key, DROP COLUMN IF EXISTS source_bills, DROP COLUMN IF EXISTS tax_as_printed;
ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS source_key, DROP COLUMN IF EXISTS source_bills;
ALTER TABLE public.tally_migration_jobs DROP COLUMN IF EXISTS tax_ledgers;
ALTER TABLE public.tally_migration_items DROP CONSTRAINT IF EXISTS tally_migration_items_item_type_check;
ALTER TABLE public.tally_migration_items ADD CONSTRAINT tally_migration_items_item_type_check CHECK (item_type = ANY (ARRAY[
    'ledger', 'journal', 'customer', 'vendor', 'opening_balance', 'master', 'party_balance', 'unpaid_bill', 'stock_item']::text[]));

COMMIT;
