"use client";

import { Select } from "@/components/ui/field";

/**
 * IGST, or CGST with SGST, asked where nothing on record can say (POST-A-998): who a bank line was paid to, who bought an asset and where lost stock came from are in no
 * register. A tick-box that started unticked was saved as "CGST and SGST" on nobody's word; this starts on no answer, and the server refuses the tax without one.
 */
export function WhichGst({ value, onChange, label = "Which GST", disabled = false, ask = "IGST, or CGST and SGST?", yes = "IGST (another State)", no = "CGST and SGST (the same State)", className = "w-auto" }: {
  value: boolean | null; onChange: (value: boolean | null) => void; label?: string; disabled?: boolean; ask?: string; yes?: string; no?: string; className?: string;
}) {
  return (
    <Select size="sm" aria-label={label} disabled={disabled} className={className} value={value === null ? "" : value ? "yes" : "no"}
      onChange={(e) => onChange(e.target.value === "" ? null : e.target.value === "yes")}>
      <option value="">{ask}</option>
      <option value="yes">{yes}</option>
      <option value="no">{no}</option>
    </Select>
  );
}
