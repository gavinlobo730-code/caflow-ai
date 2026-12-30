"use client";

import { withComponentsUnderTheirAsset } from "@/lib/fixedAssets/components";
import { Select } from "@/components/ui/field";

export { withComponentsUnderTheirAsset };

/** Which whole asset this one is a significant part of (Schedule II para 4(a), POST-B-214). The CA decides which part is significant;
 *  the part is its own asset with its own cost and useful life, and the server refuses a link that breaks the register's shape. */
export function ComponentOfField({ value, onChange, choices, hasComponents }:
    { value: string; onChange: (v: string) => void; choices: { id: string; asset_code?: string; asset_name: string }[]; hasComponents: boolean }) {
  return (
    <label className="block space-y-1">
      <span className="block text-2xs font-medium text-ps-label">Part of another asset (optional)</span>
      <Select aria-label="Part of another asset" size="sm" value={value} onChange={(e) => onChange(e.target.value)}
        disabled={hasComponents}>
        <option value="">No, a whole asset</option>
        {choices.map((a) => <option key={a.id} value={a.id}>{a.asset_code ? `${a.asset_code} · ` : ""}{a.asset_name}</option>)}
      </Select>
      <span className="block text-3xs text-ps-hint">
        {hasComponents
          ? "This asset has components of its own, so it is a whole asset."
          : "For a part whose cost is significant and whose useful life differs from the rest (Schedule II, paragraph 4(a)). It is depreciated over its own life."}
      </span>
    </label>
  );
}
