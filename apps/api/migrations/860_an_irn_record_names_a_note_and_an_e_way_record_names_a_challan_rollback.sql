-- Rollback of migration 860: the notes' and the challan's columns, indexes and check go, and 844's two checks come back as they were.
-- A record made for a note or a challan loses the document it named. For fidelity with the previous schema, not for use.
DROP INDEX IF EXISTS public.idx_eway_bill_records_delivery_challan;
ALTER TABLE public.eway_bill_records DROP CONSTRAINT IF EXISTS eway_bill_records_names_one_document;
ALTER TABLE public.eway_bill_records DROP COLUMN IF EXISTS delivery_challan_id;
DROP INDEX IF EXISTS public.uq_einvoice_records_one_live_per_debit_note;
DROP INDEX IF EXISTS public.uq_einvoice_records_one_live_per_credit_note;
ALTER TABLE public.einvoice_records DROP CONSTRAINT IF EXISTS einvoice_records_self_invoice_type_matches;
ALTER TABLE public.einvoice_records DROP CONSTRAINT IF EXISTS einvoice_records_names_one_document;
ALTER TABLE public.einvoice_records DROP COLUMN IF EXISTS sales_debit_note_id;
ALTER TABLE public.einvoice_records DROP COLUMN IF EXISTS sales_credit_note_id;
ALTER TABLE public.einvoice_records ADD CONSTRAINT einvoice_records_names_one_document
  CHECK (num_nonnulls(sales_invoice_id, rcm_document_id) <= 1);
ALTER TABLE public.einvoice_records ADD CONSTRAINT einvoice_records_self_invoice_type_matches
  CHECK ((rcm_document_id IS NULL OR irp_supply_type IS NOT NULL)
     AND (irp_supply_type IS NULL OR sales_invoice_id IS NULL));
