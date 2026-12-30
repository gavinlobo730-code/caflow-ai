"use client";

/**
 * What the client Sales screen and the tabs it loads on demand share (POST-A-133): the toast that sits above an open drawer, and the
 * financial year's first and last day. Moved here, unchanged, when the Recurring and Statements tabs left the page.
 */
import { createPortal } from "react-dom";
import { getSupabaseClient } from "@/lib/supabase/client";
import type { ImportRow } from "@/components/CsvImportModal";
import { type OriginalDocRef } from "@/lib/imports/mappers";

// ── Toast ──────────────────────────────────────────────────────────────────

// Portal + fixed position (above the InvoiceViewDrawer's z-50 and the
// slide-over panels' z-[80]) so an error/success from an action taken
// INSIDE an open drawer (Issue, Duplicate, Delete, …) is never hidden
// behind it — a plain in-flow div here previously rendered underneath the
// drawer's own content, invisible to whatever the CA was actually looking
// at when they triggered the action.
// "warning" exists for a specific case and reads differently on purpose: an
// action that SUCCEEDED and carries a statutory consequence. A green toast
// would hide it and a red one would say the action failed — a credit note
// issued outside the CGST §34(2) window is issued, and cannot reduce tax.
export function Toast({ msg, type }: { msg: string; type: "success" | "error" | "warning" }) {
  if (!msg || typeof document === "undefined") return null;
  return createPortal(
    <div
      className={`fixed top-4 right-4 z-[110] max-w-sm rounded-lg px-4 py-3 text-sm font-medium shadow-lg ${
        type === "success"
          ? "bg-state-ready-surface border border-state-ready-border text-state-ready"
          : type === "warning"
          ? "bg-state-attention-surface border border-state-attention-border text-state-attention"
          : "bg-state-problem-surface border border-state-problem-border text-state-problem"
      }`}
    >
      {msg}
    </div>,
    document.body,
  );
}

/** FY range (April 1 to March 31) — Income Tax Act §3 */
export function fyRange(fy: string): { start: string; end: string } {
  const [y] = fy.split("-");
  const yr = parseInt(y, 10);
  return { start: `${yr}-04-01`, end: `${yr + 1}-03-31` };
}

/** The Sales screen's tabs, and the rows three of its tabs list: shared by the page and the tabs it loads on demand (POST-A-133). */
export type SalesTab = "sales-cycle" | "invoices" | "recurring" | "customers" | "receipts" | "credit-notes" | "debit-notes" | "interest" | "post-dated-cheques" | "invoice-look";

export interface Receipt {
  id: string;
  receipt_no: string;
  /** D14 — read so the row can say when a posting fell back to the firm's
   *  general Bank ledger. This tab reads PostgREST directly, so the API's
   *  stamped `posting_account_notice` never reaches it. */
  bank_account_id?: string | null;
  receipt_date: string;
  customer_id: string;
  customer_name?: string;
  amount_paise: number;
  payment_mode: string;
  reference_no: string | null;
  allocated_paise: number;
  /** Customer-deducted TDS. Part of the SETTLEMENT value: a §194J receipt of
   *  ₹98,000 cash + ₹2,000 TDS settles ₹1,00,000 of invoices. */
  tds_paise?: number;
  /** What the SERVER recorded as still unallocated, not a subtraction done
   *  here — the two differ by exactly the TDS above. */
  unallocated_paise?: number;
  is_reversed?: boolean;
  /** The day the bank returned the cheque, and the bank's reason (POST-B-234). */
  cheque_returned_on?: string | null;
  cheque_return_reason?: string | null;
  /** The receipt's currency (POST-A-752): one other than INR is a foreign-currency receipt, whose Allocated is at the invoices'
   *  booked rates and whose Amount and Unallocated are at the rate the money was received at. */
  txn_currency?: string | null;
}

export interface CreditNote {
  id: string;
  credit_note_no: string;
  credit_note_date: string;
  customer_id: string;
  customer_name?: string;
  original_invoice_id: string | null;
  original_invoice_no?: string | null;
  reason: string;
  taxable_paise: number;
  gst_paise: number;
  total_paise: number;
  status: "draft" | "issued" | "cancelled";
}

// The §34(3) increase-side mirror of CreditNote — a customer was undercharged
// on the original invoice and now owes more.
export interface SalesDebitNote {
  id: string;
  debit_note_no: string;
  debit_note_date: string;
  customer_id: string;
  customer_name?: string;
  original_invoice_id: string | null;
  original_invoice_no?: string | null;
  reason: string;
  taxable_paise: number;
  gst_paise: number;
  total_paise: number;
  status: "draft" | "issued";
}

/** apex-sales-purchases-10: Credit Notes and Debit Notes used to load the
 * client's WHOLE invoice register on every mount of the tab, purely so an
 * import's invoice_no column could be resolved — for a client with thousands
 * of invoices, opening an empty note tab paged the entire invoice table.
 * Resolves only the invoice numbers the uploaded rows actually reference,
 * right before building the notes, chunked so the .in() filter stays within
 * a reasonable URL length on a large CSV. */
export async function lookupOriginalInvoices(clientId: string, rows: ImportRow[]): Promise<OriginalDocRef[]> {
  const invoiceNos = Array.from(new Set(
    rows.map((r) => (r.invoice_no ?? "").trim()).filter(Boolean)
  ));
  if (invoiceNos.length === 0) return [];
  const supabase = getSupabaseClient();
  const out: OriginalDocRef[] = [];
  const CHUNK = 200;
  for (let i = 0; i < invoiceNos.length; i += CHUNK) {
    const { data } = await supabase
      .from("client_sales_invoices")
      .select("id, invoice_no, customer_id, is_interstate, txn_currency")
      .eq("client_id", clientId)
      .is("deleted_at", null)
      .in("invoice_no", invoiceNos.slice(i, i + CHUNK));
    for (const r of (data ?? []) as Array<{ id: string; invoice_no: string; customer_id: string; is_interstate: boolean; txn_currency: string | null }>) {
      out.push({ id: r.id, no: r.invoice_no, partyId: r.customer_id, isInterstate: r.is_interstate, currency: r.txn_currency });
    }
  }
  return out;
}
