"use client";

/**
 * THE IRN OF A SELF-INVOICE (POST-A-711). From 1 January 2027 a self-invoice under s.31(3)(f) is prepared through the IRP by a
 * client above the e-invoice turnover limit (Notification 04/2026-Central Tax), under supply type RCMDOM or RCMIMP (FORM GST
 * INV-01 schema 1.2). The IRP takes one dated 15 December 2026 or later (GSTN advisory 688).
 *
 * The document's own panel is the one place that prepares a record and records an IRN, as the invoice's compliance panel is for a
 * sales invoice. The section itself is shared with the credit and debit notes (`components/gst/IrnRecordSection`); this says which
 * documents it is offered on. The supply type is the server's, read from the supplier.
 */
import { api } from "@/lib/api";
import { IrnRecordSection } from "@/components/gst/IrnRecordSection";

/** The day the IRP first takes a self-invoice (GSTN advisory 688); a document dated earlier is offered nothing. */
const IRP_ACCEPTS_FROM = "2026-12-15";

export function SelfInvoiceIrn({ clientId, doc }: {
  clientId: string;
  doc: { id: string; document_no: string; document_date: string };
}) {
  if (String(doc.document_date).slice(0, 10) < IRP_ACCEPTS_FROM) return null;
  return (
    <IrnRecordSection clientId={clientId} documentId={doc.id} what="self-invoice" filter="rcmDocumentId"
      prepare={() => api.einvoice.prepareForSelfInvoice(clientId, doc)}>
      From 1 January 2027 a self-invoice is prepared through the IRP by a client above the e-invoice turnover limit
      (Notification 04/2026-Central Tax). The missing-IRN list says whether this one owes an IRN. Obtain it on the IRP,
      then record it here; nothing is sent from here.
    </IrnRecordSection>
  );
}
