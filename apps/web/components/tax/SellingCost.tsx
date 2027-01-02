"use client";

import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { sellingCostFrom } from "@/lib/income-tax/sellingCost";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";

const WHAT_COUNTS = "The brokerage or commission, a lawyer's fee, any stamp duty the seller paid. Leave out securities transaction tax, which is never deducted. Type 0 if nothing was spent.";

/** What it cost to sell an asset. A blank box is not recorded and is asked for; a 0 is an answer. */
export function SellingCostField({ label, value, onChange }: { label: string; value: string; onChange: (text: string) => void }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="text-xs font-medium text-ps-body block mb-1">{label}</label>
      <Input id={id} inputMode="decimal" value={value} onChange={e => onChange(e.target.value)} placeholder="Not recorded" />
      <p className="text-2xs text-ps-label mt-1">{WHAT_COUNTS}</p>
    </div>
  );
}

/** The same fact of something already recorded, saved by itself. `onSave` says what went wrong, or nothing. */
export function SellingCostAnswer({ label, recorded, onSave, disabled = false }: {
  label: string; recorded: number | null; onSave: (paise: number | null) => Promise<string | null>; disabled?: boolean;
}) {
  const id = useId();
  const [text, setText] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [wrong, setWrong] = useState<string | null>(null);
  const shown = text ?? (recorded === null ? "" : rupeeInputFromPaise(recorded));
  async function save() {
    const said = sellingCostFrom(shown);
    if (said === undefined) { setWrong("Enter what selling cost in rupees, like 1500 or 1,25,000."); return; }
    setSaving(true); setWrong(null);
    try {
      const problem = await onSave(said);
      if (problem) setWrong(problem);
      else setText(null);
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="max-w-xs">
      <label htmlFor={id} className="text-2xs text-ps-label block">{label}</label>
      <div className="mt-1 flex items-center gap-2">
        <Input id={id} size="sm" inputMode="decimal" value={shown} disabled={disabled || saving} placeholder="Not recorded" aria-describedby={`${id}-what`}
          onChange={e => { setText(e.target.value); setWrong(null); }} />
        <Button size="sm" variant="outline" onClick={save} disabled={disabled || saving || text === null} aria-label={`Save: ${label}`}>{saving ? "Saving…" : "Save"}</Button>
      </div>
      <p id={`${id}-what`} className="text-3xs text-ps-hint mt-1">{WHAT_COUNTS}</p>
      {wrong && <p role="alert" className="text-3xs text-state-problem mt-1">{wrong}</p>}
    </div>
  );
}
