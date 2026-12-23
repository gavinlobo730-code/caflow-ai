"use client";

import type { CorrectionForm } from "@/lib/fixedAssets/correction";

const INPUT = "w-full border border-ps-border rounded-lg px-3 py-2 text-xs text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand-light bg-white";

/** The input credit on the purchase of an asset brought over (POST-B-226). Recorded and posted nowhere: its cost is the opening balances'. */
export function OpeningCreditFields({ form, set }: { form: CorrectionForm; set: (k: keyof CorrectionForm, v: string) => void }) {
  return (
    <fieldset className="border border-ps-border rounded-lg p-3 space-y-3">
      <legend className="text-2xs font-medium text-ps-label px-1">GST on the purchase</legend>
      <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
        {([["igst_rs", "IGST (₹)"], ["cgst_rs", "CGST (₹)"], ["sgst_rs", "SGST (₹)"]] as const).map(([k, label]) => (
          <label key={k} className="block text-2xs text-ps-label">{label}
            <input className={INPUT} inputMode="decimal" value={form[k]} onChange={(e) => set(k, e.target.value)} />
          </label>
        ))}
      </div>
      <label className="block text-2xs text-ps-label">Input credit taken on it
        <select className={INPUT} value={form.credit_taken} onChange={(e) => set("credit_taken", e.target.value)}>
          <option value="">Not recorded</option>
          <option value="yes">Yes</option>
          <option value="no">No, the tax is in the cost</option>
        </select>
      </label>
      <p className="text-3xs text-ps-hint">
        This asset was brought over, so recording this moves nothing in the books. It is read when the asset is sold (section 18(6)) and by Rule 43.
      </p>
    </fieldset>
  );
}
