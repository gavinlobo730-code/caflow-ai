-- Rollback of migration 844: drops the self-invoice index, the three checks and the two columns. After this an IRN record can
-- name only a sales invoice again, and any record made for a self-invoice loses the document and supply type it named. For
-- fidelity with the previous schema, not for use.
DROP INDEX IF EXISTS public.uq_einvoice_records_one_live_per_self_invoice;
ALTER TABLE public.einvoice_records DROP CONSTRAINT IF EXISTS einvoice_records_self_invoice_type_matches;
ALTER TABLE public.einvoice_records DROP CONSTRAINT IF EXISTS einvoice_records_names_one_document;
ALTER TABLE public.einvoice_records DROP CONSTRAINT IF EXISTS einvoice_records_irp_supply_type_check;
ALTER TABLE public.einvoice_records DROP COLUMN IF EXISTS irp_supply_type;
ALTER TABLE public.einvoice_records DROP COLUMN IF EXISTS rcm_document_id;
