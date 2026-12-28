"use client";

import { Button } from "@/components/ui/button";
import type { PrintedFigures, printedBoxes } from "@/lib/purchases/printedFigures";

/**
 * The tax and the total on the supplier's own bill (POST-A-948), for a bill whose paper is a few paise away from what its lines work out to. Closed until
 * a person opens it, because most bills agree. What it does to the bill is the server's preview, shown beside the total.
 */
export function PrintedFiguresFields({ boxes, locked, open, onOpen, onChange }: {
  boxes: ReturnType<typeof printedBoxes>;
  locked: boolean;
  open: boolean;
  onOpen: (open: boolean) => void;
  onChange: (key: keyof PrintedFigures, value: string) => void;
}) {
  return (
    <details open={open} onToggle={(e) => onOpen(e.currentTarget.open)} className="border-t border-ps-border pt-2 mt-1">
      <summary className="cursor-pointer text-3xs font-medium text-ps-label">The supplier&apos;s bill says something else</summary>
      <p className="mt-1 text-3xs text-ps-hint">
        {locked
          ? "Recorded from the supplier's bill."
          : "Type what is printed on the bill, where it is not what is shown above. A difference of under a rupee is recorded as it is printed, so the credit agrees with GSTR-2B. Leave a box blank to use ours."}
      </p>
      <div className="mt-1.5 space-y-1.5">
        {boxes.map((b) => (
          <div key={b.key} className="flex items-center justify-between gap-2">
            <label htmlFor={`pb-printed-${b.key}`} className="text-3xs text-ps-label">{b.label}</label>
            <input id={`pb-printed-${b.key}`} inputMode="decimal" value={b.value} onChange={(e) => onChange(b.key, e.target.value)} disabled={locked}
              placeholder="0.00"
              className="w-28 px-2 py-1 text-xs text-right font-mono bg-white border border-ps-border rounded focus:outline-none focus:ring-2 focus:ring-brand disabled:bg-ps-bg disabled:text-ps-hint" />
          </div>
        ))}
      </div>
    </details>
  );
}

/** The figures an AI reading found printed on the document, offered where they are a few paise from the lines and not already the ones in use. */
export function OfferTheDocumentsFigures({ read, recorded, onUse }: {
  read: PrintedFigures | null;
  recorded: PrintedFigures;
  onUse: (figures: PrintedFigures) => void;
}) {
  if (!read || JSON.stringify(read) === JSON.stringify(recorded)) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-3xs text-ps-body">
      <span>The document&apos;s tax or total is a few paise from what the lines work out to.</span>
      <Button variant="plain" size="none" onClick={() => onUse(read)} className="text-3xs text-brand hover:underline">Use the figures on the document</Button>
    </div>
  );
}
