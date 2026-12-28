-- 946: this year's Tally sales and purchases come in as sales invoices and purchase bills (POST-B-175).
--
--   `tally_migration_items` holds the two kinds. A past year's stay `journal` (944): an entry that goes on no return.
--   `source_key` on an invoice and on a bill: the id the document had in the books it came from, one a client. An import that stops half way and is run
--   again finds what it made by it, and the same voucher in a second file makes nothing.
--   `source_bills` beside it: the references the old books kept the document under, which a receipt or a payment brought in later is set against by name.
--   `client_sales_invoices.tax_as_printed`: its tax is the figure it was issued with outside this product, within a rupee of what its lines work out to
--   (945 is the same for a bill). A draft that is edited keeps it while its lines still come to it.
--   `tally_migration_jobs.tax_ledgers`: which ledgers of the file are CGST, SGST, IGST, cess, TDS and TCS ledgers. Tally says it in the masters file only, and
--   a day book read later needs it. 944's `voucher_types` is the same for the voucher types.
--
-- Every column is the API's own to write: the signed-in role holds no write on the document headers (563) and neither job table needs a new grant.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.tally_migration_items DROP CONSTRAINT IF EXISTS tally_migration_items_item_type_check;
ALTER TABLE public.tally_migration_items ADD CONSTRAINT tally_migration_items_item_type_check CHECK (item_type = ANY (ARRAY[
    'ledger', 'journal', 'customer', 'vendor', 'opening_balance', 'master', 'party_balance', 'unpaid_bill', 'stock_item', 'sales_invoice',
    'purchase_bill']::text[]));

ALTER TABLE public.tally_migration_jobs ADD COLUMN IF NOT EXISTS tax_ledgers JSONB;

ALTER TABLE public.client_sales_invoices
    ADD COLUMN IF NOT EXISTS tax_as_printed BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS source_key     TEXT,
    ADD COLUMN IF NOT EXISTS source_bills   JSONB;
ALTER TABLE public.purchase_bills
    ADD COLUMN IF NOT EXISTS source_key   TEXT,
    ADD COLUMN IF NOT EXISTS source_bills JSONB;

CREATE UNIQUE INDEX IF NOT EXISTS client_sales_invoices_source_key_once ON public.client_sales_invoices (client_id, source_key) WHERE source_key IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS purchase_bills_source_key_once ON public.purchase_bills (client_id, source_key) WHERE source_key IS NOT NULL;

COMMENT ON COLUMN public.client_sales_invoices.tax_as_printed IS
  'The tax on the lines is the figure the invoice was issued with outside this product, within a rupee of what the lines work out to.';
COMMENT ON COLUMN public.client_sales_invoices.source_key IS 'The id the invoice had in the books it was imported from. NULL for one made here.';
COMMENT ON COLUMN public.purchase_bills.source_key IS 'The id the bill had in the books it was imported from. NULL for one made here.';
COMMENT ON COLUMN public.client_sales_invoices.source_bills IS 'The references the old books kept the invoice under: [{reference, kind, amount_paise}].';
COMMENT ON COLUMN public.purchase_bills.source_bills IS 'The references the old books kept the bill under: [{reference, kind, amount_paise}].';
COMMENT ON COLUMN public.tally_migration_jobs.tax_ledgers IS 'What this file said of its tax ledgers: a ledger''s name -> the tax it holds.';

COMMIT;
