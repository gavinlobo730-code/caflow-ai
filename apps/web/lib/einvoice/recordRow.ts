/**
 * What a row of the firm-level e-invoice list says about one IRN record
 * (POST-A-065).
 *
 * A record belongs on an invoice. The invoice's own compliance panel is where one
 * is prepared (it reads the invoice's GST treatment and refuses a record that
 * contradicts it) and where its IRN is recorded, so this list only SHOWS records
 * and says, for each, where the next step happens. A record that names no
 * invoice in this product is said so in words rather than rendered as an ordinary
 * one: nothing can attach its IRN to an invoice, and the worklist of invoices
 * that still need an IRN cannot see it. The server accepts such a record (an
 * invoice raised outside the product), and one exists, so the list has to be
 * able to show it.
 *
 * Relative imports only: node loads this file directly in the unit tests.
 */

export type RecordLike = {
  status?: string | null;
  irn?: string | null;
  sales_invoice_id?: string | null;
  /** A record may name another document in place of a sales invoice (POST-A-711, POST-A-067). */
  rcm_document_id?: string | null;
  sales_credit_note_id?: string | null;
  sales_debit_note_id?: string | null;
};

/** The document a record names, in a sentence's words and as the ledger drill-through names it; null where it names none here. */
export function documentNamed(r: RecordLike): { word: string; source: string | null; id: string } | null {
  for (const [id, word, source] of [
    [r.sales_invoice_id, "invoice", "sales_invoice"], [r.sales_credit_note_id, "credit note", "credit_note"],
    [r.sales_debit_note_id, "debit note", "sales_debit_note"], [r.rcm_document_id, "self-invoice", null],
  ] as const) {
    if (id && String(id).trim()) return { word, source, id: String(id) };
  }
  return null;
}

export type RecordRow = {
  /** Whether the record names a document this product holds. */
  linked: boolean;
  /** The one sentence under the invoice number saying what stands. */
  line: string;
  /** What the link beside the row says, or null where the row has no invoice to open. */
  openLabel: string | null;
};

export function describeRecord(r: RecordLike): RecordRow {
  const named = documentNamed(r);
  const status = (r.status ?? "").toLowerCase();

  if (!named) {
    return {
      linked: false,
      line: status === "cancelled"
        ? "Cancelled. It named no invoice in this product."
        : "Names no invoice in this product, so no invoice here shows this IRN and the list of invoices that still need one cannot count it.",
      openLabel: null,
    };
  }
  // A self-invoice is opened from its purchase bill, which the record does not name, so its row says where to go and links to nothing.
  const open = named.source ? `Open ${named.word}` : null;
  if (status === "generated") {
    return { linked: true, line: `IRN recorded against the ${named.word}.`, openLabel: open };
  }
  if (status === "cancelled") {
    return { linked: true, line: `IRN cancellation recorded against the ${named.word}.`, openLabel: open };
  }
  return {
    linked: true,
    line: `Prepared. Generate the IRN on the IRP portal, then record it on the ${named.word}${named.source ? "" : ", in Purchases"}.`,
    openLabel: open && `${open} to record the IRN`,
  };
}
