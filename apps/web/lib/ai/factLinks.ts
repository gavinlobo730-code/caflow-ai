/**
 * Where a figure the AI read from the books is kept, as an address in the client's own workspace (POST-B-082).
 *
 * The server names WHAT a line is about (`record`: an invoice, a bill, a built GSTR-3B); this says where that opens. A lookup as a whole opens the
 * screen that shows the same figures. A kind this does not know gets no link, never a guessed one.
 */
import { billDrawerHref, invoiceDrawerHref } from "../invoices/workspaceNav.ts";

export interface FactRecord { kind: string; id: string }

const SCREENS: Record<string, { path: string; label: string }> = {
  gst: { path: "compliance/gst?tab=gstr3b", label: "Open GSTR-3B" },
  receivables: { path: "reports/ageing?tab=receivables", label: "Open receivables ageing" },
  payables: { path: "reports/ageing?tab=payables", label: "Open payables ageing" },
  tds: { path: "compliance/tds", label: "Open TDS" },
  compliance: { path: "compliance", label: "Open compliance" },
};

/** The screen a lookup's figures are on, or null where none is known. */
export function factScreen(clientId: string, key: string): { href: string; label: string } | null {
  const at = SCREENS[key];
  return at ? { href: `/clients/${clientId}/${at.path}`, label: at.label } : null;
}

/** The record one line is about, or null where it is about no single record or one this cannot open. */
export function recordHref(clientId: string, record: FactRecord | null | undefined): string | null {
  if (!record?.id) return null;
  if (record.kind === "invoice") return invoiceDrawerHref(clientId, record.id);
  if (record.kind === "bill") return billDrawerHref(clientId, record.id);
  return null;
}
