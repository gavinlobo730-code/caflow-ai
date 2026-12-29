import type { KeptDocument } from "./keptDocuments.ts";

/** Every record that keeps papers through the server's kept-documents routes (POST-A-736): what a person calls it, and what the paper behind it usually is. The keys
 *  and the permission each asks are the server's (`services/kept_documents_service.KINDS`); a test holds the two lists to each other. */
export const PAPER_KINDS = {
  quotation: { what: "quotation", hint: "The customer's enquiry, their approval or the drawing it was priced from.", example: "Approval mail", change: ["invoice", "write"] },
  "sales-order": { what: "sales order", hint: "The customer's purchase order or contract.", example: "Purchase order 44", change: ["invoice", "write"] },
  "credit-note": { what: "credit note", hint: "The customer's claim or the goods return note behind it.", example: "Goods return note", change: ["accounting", "write"] },
  "debit-note": { what: "debit note", hint: "The letter or the working behind the extra charge.", example: "Price revision letter", change: ["accounting", "write"] },
  receipt: { what: "receipt", hint: "The payment advice, a picture of the cheque or the bank's slip.", example: "Payment advice", change: ["accounting", "write"] },
  "supplier-payment": { what: "payment", hint: "The payment advice, a picture of the cheque or the bank's slip.", example: "NEFT slip", change: ["accounting", "write"] },
  customer: { what: "customer", hint: "Their GST registration certificate, PAN or agreement.", example: "GST certificate", change: ["accounting", "write"] },
  supplier: { what: "supplier", hint: "Their Udyam certificate, GST registration certificate, PAN or agreement.", example: "Udyam certificate", change: ["accounting", "write"] },
  "fixed-asset": { what: "asset", hint: "The purchase invoice, the warranty or the insurance policy.", example: "Purchase invoice", change: ["accounting", "write"] },
  "asset-valuation": { what: "entry", hint: "The valuer's report, or the working behind what the asset can fetch or earn.", example: "Valuation report", change: ["accounting", "write"] },
  "tds-challan": { what: "challan", hint: "The paid challan as the bank or the portal gave it.", example: "Challan 00123", change: ["tds", "compute"] },
  task: { what: "task", hint: "Whatever the work needs: a letter, a working, a mail.", example: "Client's letter", change: ["task", "write"] },
} as const satisfies Record<string, { what: string; hint: string; example: string; change: readonly [string, string] }>;

export type PaperKind = keyof typeof PAPER_KINDS;

/** Where each kind's papers are read and added, and where one is taken off. Written out, because each kind is a route of its own asking its own
 *  permission, and a path in full is one the tests can hold to the server's. */
export const PAPER_ROUTES: Record<PaperKind, { papers: (id: string) => string; takeOff: (id: string) => string }> = {
  quotation: { papers: (id) => `/api/kept-documents/quotation/${id}`, takeOff: (id) => `/api/kept-documents/quotation/${id}/remove` },
  "sales-order": { papers: (id) => `/api/kept-documents/sales-order/${id}`, takeOff: (id) => `/api/kept-documents/sales-order/${id}/remove` },
  "credit-note": { papers: (id) => `/api/kept-documents/credit-note/${id}`, takeOff: (id) => `/api/kept-documents/credit-note/${id}/remove` },
  "debit-note": { papers: (id) => `/api/kept-documents/debit-note/${id}`, takeOff: (id) => `/api/kept-documents/debit-note/${id}/remove` },
  receipt: { papers: (id) => `/api/kept-documents/receipt/${id}`, takeOff: (id) => `/api/kept-documents/receipt/${id}/remove` },
  "supplier-payment": { papers: (id) => `/api/kept-documents/supplier-payment/${id}`, takeOff: (id) => `/api/kept-documents/supplier-payment/${id}/remove` },
  customer: { papers: (id) => `/api/kept-documents/customer/${id}`, takeOff: (id) => `/api/kept-documents/customer/${id}/remove` },
  supplier: { papers: (id) => `/api/kept-documents/supplier/${id}`, takeOff: (id) => `/api/kept-documents/supplier/${id}/remove` },
  "fixed-asset": { papers: (id) => `/api/kept-documents/fixed-asset/${id}`, takeOff: (id) => `/api/kept-documents/fixed-asset/${id}/remove` },
  "asset-valuation": { papers: (id) => `/api/kept-documents/asset-valuation/${id}`, takeOff: (id) => `/api/kept-documents/asset-valuation/${id}/remove` },
  "tds-challan": { papers: (id) => `/api/kept-documents/tds-challan/${id}`, takeOff: (id) => `/api/kept-documents/tds-challan/${id}/remove` },
  task: { papers: (id) => `/api/kept-documents/task/${id}`, takeOff: (id) => `/api/kept-documents/task/${id}/remove` },
};

/** The server's answer after a read or a change: the list as it now stands. */
export interface RecordPapers {
  documents: KeptDocument[];
  /** Why a stored list could not be read, in words; null when it was. */
  unreadable: string | null;
  client_id: string | null;
  /** False once a note is issued: a paper may still be added and none taken off. */
  can_remove: boolean;
}

const sameOne = (a: KeptDocument, b: KeptDocument) => (a.document_id ? a.document_id === b.document_id : !b.document_id && a.url === b.url);

/** The one paper two lists differ by: what was added, or what was taken off. Null where nothing differs. */
export function paperChanged(before: readonly KeptDocument[], after: readonly KeptDocument[]): { added: KeptDocument } | { removed: KeptDocument } | null {
  const added = after.find((d) => !before.some((k) => sameOne(k, d)));
  if (added) return { added };
  const removed = before.find((k) => !after.some((d) => sameOne(k, d)));
  if (removed) return { removed };
  // The same link typed twice: the server says it is already there, in its own words.
  return after.length > before.length ? { added: after[after.length - 1] } : null;
}
