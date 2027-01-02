"use client";

import { Select } from "@/components/ui/field";

/** A fact the answer turns on and nothing on record holds. It starts on no answer: a tick-box that starts unticked is saved as "no" on nobody's word (POST-A-998). */
export function AskYesNo({ label, value, onChange, yes = "Yes", no = "No", hint, disabled = false, onFile = false }: {
  label: string; value: boolean | null; onChange: (value: boolean | null) => void; yes?: string; no?: string; hint?: React.ReactNode; disabled?: boolean;
  /** An answer is on file: it is corrected and not taken away, so "Not stated" is not offered (the server reads an empty answer on an edit as "not changed"). */
  onFile?: boolean;
}) {
  return (
    <label className="text-2xs text-ps-label block">{label}
      <Select size="sm" className="mt-1" disabled={disabled} value={value === null ? "" : value ? "yes" : "no"}
        onChange={(e) => onChange(e.target.value === "" ? null : e.target.value === "yes")}>
        {!onFile && <option value="">Not stated</option>}
        <option value="yes">{yes}</option>
        <option value="no">{no}</option>
      </Select>
      {hint && <span className="text-3xs text-ps-hint">{hint}</span>}
    </label>
  );
}
