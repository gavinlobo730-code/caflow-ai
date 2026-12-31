"use client";

/** One delivery: an objection to it and the day it was put right, the bill it came on where nobody ordered it, and cancelling it (POST-B-210). */
import { DocumentLines, type DocumentLineColumn } from "@/components/documents/DocumentLines";
import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { EntityLookup } from "@/components/lookups/EntityLookup";
import { api, type GoodsReceipt } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";

interface ReceiptLine {
  id: string; description: string; hsn_sac: string | null; quantity: string | number; unit: string | null; rejected_qty: string | number | null;
  rejection_reason: string | null;
}
const LINE_COLUMNS: readonly DocumentLineColumn<ReceiptLine>[] = [
  { head: "Description", cell: (l) => l.description },
  { head: "HSN", cell: (l) => l.hsn_sac || "—" },
  { head: "Arrived", cell: (l) => [l.quantity, l.unit].filter(Boolean).join(" "), number: true },
  { head: "Refused", cell: (l) => (Number(l.rejected_qty ?? 0) > 0 ? String(l.rejected_qty) : "—"), number: true },
  { head: "Why refused", cell: (l) => l.rejection_reason || "—" },
];

export interface BillChoice { id: string; bill_no: string | null; our_reference: string | null; bill_date: string; vendor_name: string }

export function GoodsReceiptPanel({ clientId, receipt, canWrite, searchBills, onClose, onChanged }: {
  clientId: string; receipt: GoodsReceipt; canWrite: boolean; searchBills: (q: string) => Promise<BillChoice[]>; onClose: () => void; onChanged: () => Promise<void>;
}) {
  const { flight } = useSingleFlight();
  const dates = useDateProblems();
  const [day, setDay] = useState("");
  const [bill, setBill] = useState<BillChoice | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { setDay(""); setBill(null); setProblem(null); }, [receipt.id]);

  const open = !!receipt.objection_raised_on && !receipt.objection_removed_on;
  const cancelled = receipt.status === "cancelled";
  const which = open ? "Put right on" : "Objected on";

  async function change(asked: () => Promise<{ success: boolean; error?: string | null }>, failed: string) {
    setProblem(null);
    try {
      const res = await asked();
      if (!res.success) throw new Error(res.error ?? failed);
      setDay("");
      setBill(null);
      await onChanged();
    } catch (e) {
      setProblem(failureSentence(e, failed, "write"));
    }
  }

  async function objection() {
    if (dates.first) { dates.refuseWith(setProblem); return; }
    if (!day) { setProblem(`${which}: give the day.`); return; }
    await change(() => api.purchaseCycle.updateReceipt(receipt.id, clientId, open ? { objection_removed_on: day } : { objection_raised_on: day }), "The objection was not recorded.");
  }

  async function cancel() {
    if (!(await confirmDialog({ title: "Cancel this delivery?", message: "It stops counting as received, against its order and at a period end.", confirmLabel: "Cancel the delivery", danger: true }))) return;
    await change(() => api.purchaseCycle.updateReceipt(receipt.id, clientId, { status: "cancelled" }), "The delivery was not cancelled.");
  }

  return (
    <section className="rounded-xl border border-ps-border bg-white p-4 shadow-sm" aria-label={`Goods receipt ${receipt.document_no}`}>
      <div className="mb-2 flex items-center justify-between gap-3">
        <h4 className="text-sm font-semibold">{receipt.document_no}, arrived {formatDate(receipt.received_on)}</h4>
        <button type="button" aria-label="Close this delivery" onClick={onClose}><X size={14} /></button>
      </div>
      {problem && <div className="mb-3"><Callout tone="problem">{problem}</Callout></div>}
      <div className="mb-3">
        <DocumentLines read={() => api.purchaseCycle.receiptLines(receipt.id, clientId)} version={`${receipt.id}:${receipt.status}`} columns={LINE_COLUMNS} />
      </div>
      {cancelled && <p className="text-sm text-ps-label">This delivery is cancelled.</p>}
      {!cancelled && !canWrite && (
        <p className="text-sm text-ps-body">
          {receipt.objection_raised_on ? `Objected on ${formatDate(receipt.objection_raised_on)}${receipt.objection_removed_on ? ` and put right on ${formatDate(receipt.objection_removed_on)}` : ", and not put right yet"}.` : "Nobody has objected to it."}
        </p>
      )}
      {!cancelled && canWrite && (
        <div className="space-y-4 text-sm">
          {receipt.objection_removed_on
            ? <p className="text-ps-body">Objected on {formatDate(receipt.objection_raised_on)} and put right on {formatDate(receipt.objection_removed_on)}.</p>
            : (
              <div className="flex flex-wrap items-end gap-2">
                {open && <p className="w-full text-ps-body">Objected on {formatDate(receipt.objection_raised_on)}, and not put right yet.</p>}
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">{which}</span>
                  <DateInput id="grn-objection" value={day} onChange={setDay} notAfter={todayIstISO()} notBefore={(open ? receipt.objection_raised_on : receipt.received_on) ?? null}
                    onStateChange={dates.watch("objection", which, { afterMax: true })} className="px-2 py-1.5" />
                </label>
                <Button size="sm" variant="outline" flight={flight} onClick={() => objection()}>{open ? "The objection was put right" : "Record an objection in writing"}</Button>
              </div>
            )}
          {!receipt.order_id && (
            <div className="flex flex-wrap items-end gap-2">
              {receipt.billed_on_bill_id
                ? (
                  <>
                    <p className="text-ps-body">The bill it came on is recorded.</p>
                    <Button size="sm" variant="outline" flight={flight} onClick={() => change(() => api.purchaseCycle.billedOn(receipt.id, clientId, null), "That was not taken back.")}>That is the wrong bill</Button>
                  </>
                ) : (
                  <>
                    <div className="w-72 max-sm:w-full">
                      <span className="mb-1 block text-ps-label">Nobody ordered this. It was billed on</span>
                      <EntityLookup<BillChoice> items={bill ? [bill] : []} value={bill?.id ?? ""} onChange={(id) => { if (!id) setBill(null); }} onSelect={setBill}
                        getId={(b) => b.id} getLabel={(b) => b.bill_no || b.our_reference || b.id} getSecondary={(b) => `${b.vendor_name} · ${formatDate(b.bill_date)}`}
                        fetchOptions={searchBills} placeholder="Search bill number, reference, vendor or date…" emptyText="No matching bills" clearable size="sm" ariaLabel="Bill this delivery came on" />
                    </div>
                    <Button size="sm" variant="outline" disabled={!bill} flight={flight}
                      onClick={() => change(() => api.purchaseCycle.billedOn(receipt.id, clientId, bill?.id ?? null), "The bill was not recorded.")}>Record the bill</Button>
                  </>
                )}
            </div>
          )}
          <Button size="sm" variant="outline" flight={flight} onClick={() => cancel()}>Cancel the delivery</Button>
        </div>
      )}
    </section>
  );
}
