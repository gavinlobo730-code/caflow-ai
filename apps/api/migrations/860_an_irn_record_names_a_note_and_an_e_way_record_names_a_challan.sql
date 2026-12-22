-- POST-A-067 and POST-A-439. An IRN record can name a credit or debit note, and an e-way bill record can name a delivery challan.
--
-- NOTES. Notification 13/2020-Central Tax (as amended) has a notified person "prepare invoice and other prescribed documents, in
-- terms of sub-rule (4) of rule 48", the IRP's own document types are INV, CRN and DBN, and GSTN's advisory 543 applies the
-- thirty-day limit to "all document types (Invoices/Credit Notes/Debit Notes) for which an IRN is to be generated". The texts are
-- stored under docs/compliance/sources/. einvoice_records could name a sales invoice or a self-invoice only, so an IRN obtained for
-- a note could not be recorded against it and the missing-IRN list could not tell which notes already have one.
--
-- CHALLANS. CGST Rule 138(1) reaches a movement "for reasons other than supply" as well as a supply, and its second Explanation
-- values the consignment on "an invoice, a bill of supply or a delivery challan, as the case may be", so goods that leave on a Rule
-- 55 challan can need an e-way bill of their own. eway_bill_records could name a sales invoice only.
--
-- What this adds:
--   * einvoice_records.sales_credit_note_id and sales_debit_note_id; a record names at most ONE document (844's check widened to the
--     four), a self-invoice's supply type stays off a note's record, and one live record per note, as 518 and 844 hold for the others;
--   * eway_bill_records.delivery_challan_id, never beside a sales invoice. SEVERAL records may name one challan, as several may name
--     one invoice: a second consignment or a new vehicle is a second e-way bill (POST-A-263).
--
-- Additive and nullable: no existing row changes and every row there names one document or none, so no check can fail on data. IF NOT
-- EXISTS and DROP IF EXISTS keep it safe to run twice.

ALTER TABLE public.einvoice_records
  ADD COLUMN IF NOT EXISTS sales_credit_note_id UUID REFERENCES public.credit_notes(id),
  ADD COLUMN IF NOT EXISTS sales_debit_note_id UUID REFERENCES public.sales_debit_notes(id);

ALTER TABLE public.einvoice_records DROP CONSTRAINT IF EXISTS einvoice_records_names_one_document;
ALTER TABLE public.einvoice_records ADD CONSTRAINT einvoice_records_names_one_document
  CHECK (num_nonnulls(sales_invoice_id, rcm_document_id, sales_credit_note_id, sales_debit_note_id) <= 1);

ALTER TABLE public.einvoice_records DROP CONSTRAINT IF EXISTS einvoice_records_self_invoice_type_matches;
ALTER TABLE public.einvoice_records ADD CONSTRAINT einvoice_records_self_invoice_type_matches
  CHECK ((rcm_document_id IS NULL OR irp_supply_type IS NOT NULL)
     AND (irp_supply_type IS NULL OR num_nonnulls(sales_invoice_id, sales_credit_note_id, sales_debit_note_id) = 0));

CREATE UNIQUE INDEX IF NOT EXISTS uq_einvoice_records_one_live_per_credit_note
    ON public.einvoice_records (sales_credit_note_id)
    WHERE sales_credit_note_id IS NOT NULL AND status <> 'cancelled';
CREATE UNIQUE INDEX IF NOT EXISTS uq_einvoice_records_one_live_per_debit_note
    ON public.einvoice_records (sales_debit_note_id)
    WHERE sales_debit_note_id IS NOT NULL AND status <> 'cancelled';

ALTER TABLE public.eway_bill_records
  ADD COLUMN IF NOT EXISTS delivery_challan_id UUID REFERENCES public.delivery_challans(id);

ALTER TABLE public.eway_bill_records DROP CONSTRAINT IF EXISTS eway_bill_records_names_one_document;
ALTER TABLE public.eway_bill_records ADD CONSTRAINT eway_bill_records_names_one_document
  CHECK (num_nonnulls(sales_invoice_id, delivery_challan_id) <= 1);

CREATE INDEX IF NOT EXISTS idx_eway_bill_records_delivery_challan
    ON public.eway_bill_records (delivery_challan_id) WHERE delivery_challan_id IS NOT NULL;

COMMENT ON COLUMN public.einvoice_records.sales_credit_note_id IS 'The credit note this IRN record is for (IRP document type CRN).';
COMMENT ON COLUMN public.einvoice_records.sales_debit_note_id IS 'The debit note to a customer this IRN record is for (IRP document type DBN).';
COMMENT ON COLUMN public.eway_bill_records.delivery_challan_id IS 'The Rule 55 delivery challan the goods moved on, in place of a sales invoice.';
