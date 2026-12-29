"use client";

/** One quotation or proforma invoice, opened from its row: print it, send it, and record what the customer said (POST-B-204). */
import { X } from "lucide-react";
import { TradeDocumentSend } from "@/components/documents/TradeDocumentSend";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { api, type SalesQuotation } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatPaise } from "@/lib/money/format";

export function QuotationPanel({ clientId, quotation, canWrite, onClose, onChanged }: {
  clientId: string; quotation: SalesQuotation; canWrite: boolean; onClose: () => void; onChanged: () => Promise<void>;
}) {
  const title = `${quotation.title || quotation.kind} ${quotation.document_no}`;
  async function move(to: { status: string; label: string; says: string }): Promise<string | null> {
    if (to.status === "cancelled" && !(await confirmDialog({ title: `Cancel ${quotation.document_no}?`, message: to.says, confirmLabel: to.label, danger: true }))) return null;
    try {
      const res = await api.salesCycle.updateQuotation(quotation.id, clientId, { status: to.status });
      if (!res.success) return res.error ?? "That was not recorded.";
      await onChanged();
      return null;
    } catch (e) {
      return failureSentence(e, "That was not recorded.", "write");
    }
  }
  return (
    <section className="rounded-xl border border-ps-border bg-white p-4 shadow-sm" aria-label={title}>
      <div className="mb-3 flex items-center justify-between gap-3">
        <h4 className="text-sm font-semibold">{title}: {quotation.customer_name || "the customer"}, {formatPaise(quotation.total_paise)}</h4>
        <button type="button" aria-label="Close this document" onClick={onClose}><X size={14} /></button>
      </div>
      <TradeDocumentSend clientId={clientId} record="quotation" id={quotation.id} version={quotation.status} canWrite={canWrite} onSent={onChanged} move={move} />
    </section>
  );
}
