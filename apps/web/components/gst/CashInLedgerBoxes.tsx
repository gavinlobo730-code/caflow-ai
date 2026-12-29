"use client";

import { CASH_HEADS, type CashInLedgerText } from "@/lib/gst/cashInLedger";
import { Input } from "@/components/ui/field";

/** The four optional boxes under a late GSTR-3B's filing date (POST-A-599): see `lib/gst/cashInLedger`. */
export function CashInLedgerBoxes({ value, onChange, disabled }: {
  value: CashInLedgerText; onChange: (next: CashInLedgerText) => void; disabled?: boolean;
}) {
  return (
    <fieldset className="space-y-1">
      <legend className="text-xs text-ps-body">Cash that stayed in the electronic cash ledger from the due date until filing (optional)</legend>
      <div className="grid grid-cols-4 gap-2 max-sm:grid-cols-1">
        {CASH_HEADS.map(([head, label]) => (
          <div key={head}>
            <label htmlFor={`gstr3b-cash-${head}`} className="text-2xs text-ps-label block">{label} ₹</label>
            <Input id={`gstr3b-cash-${head}`} inputMode="decimal" value={value[head]} disabled={disabled}
              onChange={(e) => onChange({ ...value, [head]: e.target.value })}
              className="font-mono px-2 py-1" />
          </div>
        ))}
      </div>
      <p className="text-3xs text-ps-label">The lowest balance between those two days, from the portal. It bears no interest on a return filed on or after 10 July 2024.</p>
    </fieldset>
  );
}
