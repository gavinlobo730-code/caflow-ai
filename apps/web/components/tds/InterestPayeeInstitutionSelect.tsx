"use client";

import { useEffect, useState } from "react";
import { listTdsSections, type TDSSection } from "@/lib/data/tds";
import { arrayOrEmpty } from "@/lib/api/shape";

/**
 * Whether the payee is an institution interest paid to bears no TDS (POST-A-737): a bank, a financial corporation, LIC, the Unit
 * Trust of India, an insurer or a body notified before 1 April 2020 (s.194A(3)(iii) of the 1961 Act; s.393(4), Table Sl. No. 7(a)
 * of the 2025 Act).
 *
 * Renders NOTHING unless the server says the chosen section offers the choice, so this file does not know which section that is.
 * The keys, the labels and each choice's clause arrive from `GET /api/tds/sections` (`payee_institutions`); what a choice means
 * for a bill is decided by the server, which says it on the bill. "Not stated" is the default and changes nothing.
 */
export function InterestPayeeInstitutionSelect({
  section, value, onChange, disabled,
}: {
  section: string | null | undefined;
  value: string;
  onChange: (next: string) => void;
  disabled?: boolean;
}) {
  const [sections, setSections] = useState<TDSSection[]>([]);

  useEffect(() => {
    let cancelled = false;
    listTdsSections()
      .then((r) => { if (!cancelled) setSections(arrayOrEmpty<TDSSection>(r?.sections)); })
      .catch(() => { if (!cancelled) setSections([]); });
    return () => { cancelled = true; };
  }, []);

  const entry = sections.find((s) => s.section === (section ?? "").toUpperCase());
  const choices = arrayOrEmpty<{ key: string; label: string; clause: string | null }>(entry?.payee_institutions);
  if (choices.length === 0) return null;

  return (
    <div>
      <label className="block text-xs font-medium text-ps-label mb-1" htmlFor="interest-payee-institution">
        Is the payee an institution interest paid to bears no TDS?
      </label>
      <select
        id="interest-payee-institution"
        className="w-full text-xs border border-ps-border rounded-lg px-3 py-2 bg-white disabled:opacity-40"
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="">Not stated</option>
        {choices.map((c) => (
          <option key={c.key} value={c.key}>{c.clause ? `${c.label} (${c.clause})` : c.label}</option>
        ))}
      </select>
      <p className="text-xs text-ps-label mt-1">
        Each bill says what the choice means for it. A payee recorded here bears no deduction on its interest unless the bill says
        the Act leaves the point open.
      </p>
    </div>
  );
}

export default InterestPayeeInstitutionSelect;
