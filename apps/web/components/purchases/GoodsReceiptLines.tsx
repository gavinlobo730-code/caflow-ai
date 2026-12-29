"use client";

/** What arrived, line by line (POST-B-210): the item, how much, and how much of it was turned back. A delivery has no price: its order or its bill does. */
import { ServiceCataloguePicker } from "@/components/lookups/ServiceCataloguePicker";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import type { ServiceCatalogueItem } from "@/lib/catalogue/service";

export interface ReceiptLineDraft {
  _k: number; description: string; hsn_sac: string; quantity: string; unit: string; service_catalogue_id: string | null; product: ServiceCatalogueItem | null;
  /** The order line it delivers; null on a delivery nobody ordered. */
  order_line_id: string | null; rejected: string; rejection_reason: string;
}

export function GoodsReceiptLines({ clientId, lines, onChange, onRemove }: {
  clientId: string; lines: ReceiptLineDraft[]; onChange: (index: number, part: Partial<ReceiptLineDraft>) => void; onRemove: (index: number) => void;
}) {
  return (
    <div className="space-y-2">
      {lines.map((l, i) => (
        <div key={l._k} className="grid gap-2 sm:grid-cols-7">
          {l.order_line_id
            ? <span className="self-center text-xs text-ps-label">On the order</span>
            : (
              <ServiceCataloguePicker clientId={clientId} value={l.product} ariaLabel={`Line ${i + 1} product or service`}
                onPick={(item) => onChange(i, { product: item, service_catalogue_id: item.id, description: (item.description ?? "").trim() || item.name, hsn_sac: item.hsn_sac ?? "", unit: item.unit ?? "" })} />
            )}
          <Input aria-label={`Line ${i + 1} description`} value={l.description} placeholder="Description" readOnly={!!l.order_line_id}
            onChange={(e) => onChange(i, { description: e.target.value })} className="sm:col-span-2 px-2 py-1.5 w-auto" />
          <Input aria-label={`Line ${i + 1} quantity`} value={l.quantity} placeholder="Arrived" inputMode="decimal" onChange={(e) => onChange(i, { quantity: e.target.value })} className="px-2 py-1.5 w-auto" />
          <Input aria-label={`Line ${i + 1} quantity turned back`} value={l.rejected} placeholder="Turned back" inputMode="decimal" onChange={(e) => onChange(i, { rejected: e.target.value })} className="px-2 py-1.5 w-auto" />
          <Input aria-label={`Line ${i + 1} why it was turned back`} value={l.rejection_reason} placeholder="Why" onChange={(e) => onChange(i, { rejection_reason: e.target.value })} className="px-2 py-1.5 w-auto" />
          <Button variant="link" size="none" className="self-center justify-start text-xs" onClick={() => onRemove(i)}>Remove line {i + 1}</Button>
        </div>
      ))}
    </div>
  );
}
