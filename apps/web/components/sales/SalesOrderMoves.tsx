"use client";

/** What may be done with a sales order as it stands: confirm it, close it, open it again or cancel it (POST-A-162). The server names
 *  each one and the words on its button; a draft order is offered to no delivery challan until it is confirmed. */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { api, type OrderMove } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";

export function SalesOrderMoves({ clientId, orderId, moves, onMoved }: {
  clientId: string; orderId: string; moves: readonly OrderMove[]; onMoved: () => Promise<void>;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();

  async function move(to: OrderMove) {
    if (to.status === "cancelled" && !(await confirmDialog({ title: "Cancel this order?", message: to.says, confirmLabel: to.label, danger: true }))) return;
    setProblem(null);
    try {
      const res = await api.salesCycle.updateOrder(orderId, clientId, { status: to.status });
      if (!res.success) throw new Error(res.error ?? "The order was not changed.");
      await onMoved();
    } catch (e) {
      setProblem(failureSentence(e, "The order was not changed.", "write"));
    }
  }

  if (moves.length === 0 && !problem) return null;
  return (
    <div className="mt-3 space-y-2">
      <div className="flex flex-wrap gap-2">
        {moves.map((m) => (
          <Button key={m.status} size="sm" variant="outline" title={m.says} flight={flight} onClick={() => move(m)}>{m.label}</Button>
        ))}
      </div>
      {problem && <Callout tone="problem">{problem}</Callout>}
    </div>
  );
}
