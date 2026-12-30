"use client";

/**
 * What one unit of each item on this bill weighs or takes up, so that freight can be shared by it (POST-B-224). It is kept on the item and is there for the next bill. Which figure
 * is asked for, whether one is needed and how the charge is shared are the server's; a figure is sent as it was typed.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { apiCall, getAuthToken } from "@/lib/invoices/shared";
import type { Body } from "@/lib/api/contract";

export interface Measure { name: Body<"PUT /api/purchase-bills/{bill_id}/item-measures">["name"]; label: string; why: string }

export function ItemMeasures({ clientId, billId, measure, lines, onSaved }: {
  clientId: string; billId: string; measure: Measure; lines: { item_id: string; item_name: string; measure: string | null }[]; onSaved: () => Promise<void> | void;
}) {
  const items = [...new Map(lines.map((l) => [l.item_id, l])).values()];
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const changed = items.filter((i) => typed[i.item_id] !== undefined && typed[i.item_id].trim() !== (i.measure ?? ""));

  async function save() {
    setProblem(null);
    try {
      const res = await apiCall(`/api/purchase-bills/${billId}/item-measures`, "PUT", {
        client_id: clientId, name: measure.name, figures: Object.fromEntries(changed.map((i) => [i.item_id, typed[i.item_id].trim() || null])),
      } satisfies Body<"PUT /api/purchase-bills/{bill_id}/item-measures">, await getAuthToken());
      if (!res.success) throw new Error(res.error ?? "That was not saved.");
      setTyped({});
      await onSaved();
    } catch (e) {
      setProblem(failureSentence(e, "That was not saved.", "write"));
    }
  }

  return (
    <div className="space-y-2">
      <p className="text-2xs text-ps-hint">{measure.why}</p>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <ul className="space-y-1.5" aria-label={measure.label}>
        {items.map((i) => (
          <li key={i.item_id} className="flex items-center justify-between gap-3 text-xs text-ps-body">
            {i.item_name || "An item with no name"}
            <span className="w-32 shrink-0">
              <Input size="sm" inputMode="decimal" className="text-right tabular-nums" aria-label={`${measure.label}: ${i.item_name}`} placeholder="Not recorded"
                value={typed[i.item_id] ?? i.measure ?? ""} onChange={(e) => setTyped((was) => ({ ...was, [i.item_id]: e.target.value }))} />
            </span>
          </li>
        ))}
      </ul>
      <Button size="sm" flight={flight} disabled={changed.length === 0} onClick={() => save()}>Save these</Button>
    </div>
  );
}
