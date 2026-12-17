-- POST-A-711. From 1 January 2027 a self-invoice owes an IRN, so an IRN record can name one.
--
-- Notification 04/2026-Central Tax (26-10-2026, under rule 48(4)) amends Notification 13/2020-Central Tax so that, from
-- 01-01-2027, a person above the e-invoice turnover limit prepares the invoice through the IRP also in respect of "(iii) supply
-- of goods or services or both received from an unregistered person where the tax is payable on reverse charge basis by the
-- recipient" and "(iv) import of services". Notification 05/2026-Central Tax item 67 moves FORM GST INV-01 to schema version 1.2
-- from the same day, with two new supply types: RCMDOM ("Domestic supply from unregistered person under RCM") and RCMIMP
-- ("Import of services"). Both texts are stored under docs/compliance/sources/gst-notifications/.
--
-- The document the recipient issues for either is the s.31(3)(f) self-invoice, which this product keeps in rcm_documents
-- (migration 388). einvoice_records could name only a sales invoice, so an IRN obtained for a self-invoice could not be recorded
-- against it and the missing-IRN list could not tell which self-invoices already have one. This adds:
--
--   * rcm_document_id, the self-invoice a record is for (a record names a sales invoice OR a self-invoice, never both);
--   * irp_supply_type, the supply type the IRN was obtained under: RCMDOM or RCMIMP, required on a record for a self-invoice
--     and allowed on one that names no document (a self-invoice raised outside the product), never on a sales invoice's;
--   * the same one-live-record rule migration 518 holds for a sales invoice: a cancelled record does not count.
--
-- Additive and nullable: no existing row changes, and production holds one e-invoice record, naming no document, so neither
-- check can fail on existing data. IF NOT EXISTS and the guarded constraint additions keep it safe to run twice.

ALTER TABLE public.einvoice_records
  ADD COLUMN IF NOT EXISTS rcm_document_id UUID REFERENCES public.rcm_documents(id),
  ADD COLUMN IF NOT EXISTS irp_supply_type TEXT;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'einvoice_records_irp_supply_type_check'
                   AND conrelid = 'public.einvoice_records'::regclass) THEN
    ALTER TABLE public.einvoice_records ADD CONSTRAINT einvoice_records_irp_supply_type_check
      CHECK (irp_supply_type IS NULL OR irp_supply_type IN ('RCMDOM', 'RCMIMP'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'einvoice_records_names_one_document'
                   AND conrelid = 'public.einvoice_records'::regclass) THEN
    ALTER TABLE public.einvoice_records ADD CONSTRAINT einvoice_records_names_one_document
      CHECK (num_nonnulls(sales_invoice_id, rcm_document_id) <= 1);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'einvoice_records_self_invoice_type_matches'
                   AND conrelid = 'public.einvoice_records'::regclass) THEN
    ALTER TABLE public.einvoice_records ADD CONSTRAINT einvoice_records_self_invoice_type_matches
      CHECK ((rcm_document_id IS NULL OR irp_supply_type IS NOT NULL)
         AND (irp_supply_type IS NULL OR sales_invoice_id IS NULL));
  END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_einvoice_records_one_live_per_self_invoice
    ON public.einvoice_records (rcm_document_id)
    WHERE rcm_document_id IS NOT NULL AND status <> 'cancelled';
