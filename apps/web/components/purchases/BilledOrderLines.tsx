"use client";

/** Which lines of the bill bill a purchase order, and the way to stop one doing so (POST-B-210). The order counts what they bill; the bill itself is not changed. */
import { Button } from "@/components/ui/button";
import type { PurchaseBillLine } from "@/lib/purchases/billEditor";

export function BilledOrderLines({ lines, locked, onStop }: { lines: PurchaseBillLine[]; locked: boolean; onStop: (index: number) => void }) {
  const billing = lines.map((l, i) => ({ l, i })).filter(({ l }) => l.purchaseOrderLineId);
  if (!billing.length) return null;
  return (
    <div className="rounded border border-ps-border bg-ps-bg p-3 text-xs text-ps-body" data-testid="billed-order-lines">
      <p className="font-medium text-ps-ink">Billed against a purchase order</p>
      <ul className="mt-1 space-y-1">
        {billing.map(({ l, i }) => (
          <li key={i} className="flex flex-wrap items-center gap-2">
            <span>Line {i + 1}: {l.description || "no description yet"}</span>
            {!locked && <Button variant="link" size="none" className="text-xs" onClick={() => onStop(i)}>Not for the order</Button>}
          </li>
        ))}
      </ul>
    </div>
  );
}
