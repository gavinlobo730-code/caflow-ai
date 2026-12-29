"use client";

/**
 * The items of a Bill of Entry, typed off the assessed document (POST-B-197). Nothing is worked out here: whether they add up to the header, and what stops the
 * posting where they do not, are the server's sentences on the list.
 */
import type { SupplierBillOffered } from "@/lib/api";
import { FIGURES, newItem, type EntryItem } from "@/lib/purchases/billOfEntry";
import { Field, Input, Select } from "@/components/ui/field";

export function BillOfEntryItems({ items, bill, onChange }: { items: EntryItem[]; bill: SupplierBillOffered | null; onChange: (items: EntryItem[]) => void }) {
  const set = (key: string, patch: Partial<EntryItem>) => onChange(items.map((i) => (i.key === key ? { ...i, ...patch } : i)));
  return (
    <section aria-label="Items" className="border-t border-ps-border pt-3 space-y-3">
      <div>
        <p className="text-2xs font-semibold text-ps-body">Items</p>
        <p className="text-3xs text-ps-hint leading-tight">
          Optional. Copy each item&apos;s own figures from the Bill of Entry. They must add up to the figures above before it can be posted, and each item&apos;s duty then
          joins the cost of its own goods.
        </p>
      </div>
      {items.map((item, i) => (
        <fieldset key={item.key} className="rounded-lg border border-ps-border p-3 space-y-2">
          <legend className="px-1 text-3xs text-ps-label">Item {i + 1}</legend>
          <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
            <Field size="sm" label="Description"><Input size="sm" value={item.description} onChange={(e) => set(item.key, { description: e.target.value })} /></Field>
            <Field size="sm" label="Tariff item (8 digits)"><Input size="sm" inputMode="numeric" value={item.hsn} onChange={(e) => set(item.key, { hsn: e.target.value })} /></Field>
          </div>
          <div className="grid grid-cols-4 gap-2 max-sm:grid-cols-1">
            <Field size="sm" label="Invoice serial"><Input size="sm" inputMode="numeric" value={item.invoiceSerial} onChange={(e) => set(item.key, { invoiceSerial: e.target.value })} /></Field>
            <Field size="sm" label="Item serial"><Input size="sm" inputMode="numeric" value={item.itemSerial} onChange={(e) => set(item.key, { itemSerial: e.target.value })} /></Field>
            <Field size="sm" label="Quantity"><Input size="sm" inputMode="decimal" value={item.quantity} onChange={(e) => set(item.key, { quantity: e.target.value })} /></Field>
            <Field size="sm" label="Unit code"><Input size="sm" value={item.uqc} onChange={(e) => set(item.key, { uqc: e.target.value.toUpperCase() })} /></Field>
          </div>
          <div className="grid grid-cols-4 gap-2 max-sm:grid-cols-1">
            {FIGURES.map(([k, label]) => (
              <Field key={k} size="sm" label={k === "assessable_value" ? "Item value (₹)" : `${label} (₹)`}>
                <Input size="sm" inputMode="decimal" value={item[k]} onChange={(e) => set(item.key, { [k]: e.target.value })} />
              </Field>
            ))}
          </div>
          {bill && (
            <Field size="sm" label={`Its line on bill ${bill.bill_no ?? ""}`} hint="Its duty joins the cost of that line. Left out, its duty is spread over the bill.">
              <Select size="sm" value={item.billLineId} onChange={(e) => set(item.key, { billLineId: e.target.value })}>
                <option value="">Not tied to a line</option>
                {bill.lines.map((l) => <option key={l.id} value={l.id}>{l.description || "Line with no description"}{l.is_stock ? "" : " (not a stock item)"}</option>)}
              </Select>
            </Field>
          )}
          <button type="button" onClick={() => onChange(items.filter((x) => x.key !== item.key))} className="text-2xs text-state-problem hover:underline">Remove this item</button>
        </fieldset>
      ))}
      <button type="button" onClick={() => onChange([...items, newItem()])} className="px-2.5 py-1 text-2xs border border-ps-border rounded-lg text-ps-body hover:bg-ps-bg">
        Add an item
      </button>
    </section>
  );
}
