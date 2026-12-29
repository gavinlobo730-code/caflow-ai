"use client";

/**
 * One purchase order: what is still to come, what is still to be billed, and what may be done with it (POST-B-210).
 *
 * THE SCREEN DECIDES NOTHING. The quantities, what may be done with the order as it stands and the words on each button are the server's
 * (`domain/purchases/order_cycle.order_moves`), and so is what a bill for it starts with (`services/purchase_order_billing.py`).
 */
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { X } from "lucide-react";
import { TradeDocumentSend } from "@/components/documents/TradeDocumentSend";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { api, type OrderBillSeed, type PurchaseOrderMove, type PurchaseOrderPosition } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { writePurchaseBillDuplicateSeed } from "@/lib/purchases/duplicateSeed";
import { billDetailFromOrderSeed } from "@/lib/purchases/orderBillSeed";

const COLUMNS = ["Line", "Ordered", "Received", "Still to come", "Billed", "Not billed"];

export function PurchaseOrderPanel({ clientId, orderId, canWrite, onClose, onChanged }: {
  clientId: string; orderId: string; canWrite: boolean; onClose: () => void; onChanged: () => Promise<void>;
}) {
  const router = useRouter();
  const [position, setPosition] = useState<PurchaseOrderPosition | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [read, setRead] = useState<{ notes: string[]; go: () => void } | null>(null);
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    try {
      const res = await api.purchaseCycle.orderPosition(orderId, clientId);
      const got = res.success ? objectWithLists<PurchaseOrderPosition>(res.data, "lines", "moves") : null;
      if (!got) throw new Error(res.error ?? "This order could not be read.");
      setPosition(got);
    } catch (e) {
      setProblem(failureSentence(e, "This order could not be read.", "read"));
    }
  }, [clientId, orderId]);
  useEffect(() => { setPosition(null); setProblem(null); setRead(null); void load(); }, [load]);

  async function move(to: PurchaseOrderMove) {
    if (to.status === "cancelled" && !(await confirmDialog({ title: "Cancel this order?", message: to.says, confirmLabel: to.label }))) return;
    setProblem(null);
    try {
      const res = await api.purchaseCycle.updateOrder(orderId, clientId, { status: to.status });
      if (!res.success) throw new Error(res.error ?? "The order was not changed.");
      await load();
      await onChanged();
    } catch (e) {
      setProblem(failureSentence(e, "The order was not changed.", "write"));
    }
  }

  async function bill() {
    setProblem(null);
    setRead(null);
    try {
      const res = await api.purchaseCycle.orderBillSeed(orderId, clientId);
      const answer = res.success ? objectWithLists<OrderBillSeed>(res.data, "notes") : null;
      const seed = answer ? objectWithLists<OrderBillSeed["seed"]>(answer.seed, "lines") : null;
      const detail = answer && seed ? billDetailFromOrderSeed({ ...answer, seed }) : null;
      if (!answer || !detail) throw new Error(res.error ?? "The bill could not be prepared from this order.");
      const go = () => {
        writePurchaseBillDuplicateSeed(detail, { keepOrderLinks: true });
        router.push(`/clients/${clientId}/purchases/bills/new/edit`);
      };
      if (answer.notes.length) setRead({ notes: answer.notes, go });
      else go();
    } catch (e) {
      setProblem(failureSentence(e, "The bill could not be prepared from this order.", "read"));
    }
  }

  const number = position?.order?.document_no;
  return (
    <section className="rounded-xl border border-ps-border bg-white p-4 shadow-sm" aria-label={number ? `Purchase order ${number}` : "Purchase order"}>
      <div className="mb-2 flex items-center justify-between gap-3">
        <h4 className="text-sm font-semibold">{number ? `${number}: what is still open` : "What is still open"}</h4>
        <button type="button" aria-label="Close what is still open" onClick={onClose}><X size={14} /></button>
      </div>
      {problem && <div className="mb-3"><Callout tone="problem">{problem}</Callout></div>}
      {!position && !problem && <LoadingRegion label="Reading the order"><SkeletonText lines={3} /></LoadingRegion>}
      {position && (
        <div className="space-y-3">
          <div className="overflow-x-auto rounded border border-ps-border">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-ps-bg text-left text-xs uppercase text-ps-label">{COLUMNS.map((h) => <th key={h} className="px-3 py-2">{h}</th>)}</tr>
              </thead>
              <tbody>
                {position.lines.map((l) => (
                  <tr key={l.order_line_id} className="border-t border-ps-border">
                    {[l.description, l.ordered_qty, l.received_qty, l.unreceived_qty, l.billed_qty, l.unbilled_qty].map((cell, i) => (
                      <td key={COLUMNS[i]} className="px-3 py-2 tabular-nums">{cell}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {canWrite && <div className="flex flex-wrap items-center gap-2">
            {position.order && position.order.status !== "cancelled" && position.lines.some((l) => l.unbilled_qty !== "0.000") && (
              <Button size="sm" flight={flight} onClick={() => bill()}>Enter the supplier&apos;s bill</Button>
            )}
            {position.moves.map((m) => (
              <Button key={m.status} size="sm" variant="outline" title={m.says} flight={flight} onClick={() => move(m)}>{m.label}</Button>
            ))}
          </div>}
          {read && (
            <Callout tone="note" title="Read before the bill opens">
              <ul className="list-disc space-y-1 pl-4">{read.notes.map((n) => <li key={n}>{n}</li>)}</ul>
              <Button size="sm" variant="outline" className="mt-2" onClick={read.go}>Open the bill</Button>
            </Callout>
          )}
          <TradeDocumentSend clientId={clientId} record="order" id={orderId} version={position.order?.status} canWrite={canWrite} onSent={() => undefined} />
          <p className="text-xs text-ps-label">{position.posts_nothing}</p>
        </div>
      )}
    </section>
  );
}
