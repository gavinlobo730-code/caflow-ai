"use client";

import { useEffect, useState } from "react";
import { listTdsSections, type DeductionExplain, type TDSSection } from "@/lib/data/tds";
import { arrayOrEmpty } from "@/lib/api/shape";
import { type ControlSize, Select } from "@/components/ui/field";

/**
 * What a payment is, where its section has more than one payment code on a statement from 01-04-2026 (POST-B-133).
 *
 * Renders NOTHING unless the server gives the section choices, so this file knows neither which sections those are nor what any choice is
 * called. "Not stated" is a real answer and the default: the statement then says the row has no code and why, and no code is guessed.
 *
 * `offers` is which list is meant: what one typed payment may say, or what a supplier's record may say for every payment to it.
 */
export function PaymentKindSelect({
  id, section, offers, value, onChange, disabled, emptyText = "Not stated", hint, labelClass, size,
}: {
  id: string;
  section: string | null | undefined;
  offers: "payment_kinds" | "supplier_payment_kinds";
  value: string;
  onChange: (next: string) => void;
  disabled?: boolean;
  emptyText?: string;
  hint: string;
  labelClass: string;
  size?: ControlSize;
}) {
  const [sections, setSections] = useState<TDSSection[]>([]);

  useEffect(() => {
    let cancelled = false;
    listTdsSections()
      .then((r) => { if (!cancelled) setSections(arrayOrEmpty<TDSSection>(r?.sections)); })
      .catch(() => { if (!cancelled) setSections([]); });
    return () => { cancelled = true; };
  }, []);

  const entry = sections.find((s) => s.section.toUpperCase() === (section ?? "").toUpperCase());
  const kinds = arrayOrEmpty<{ key: string; label: string }>(entry?.[offers]);
  if (kinds.length === 0) return null;

  return (
    <div>
      <label className={labelClass} htmlFor={id}>What the payment is</label>
      <Select id={id} size={size} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        <option value="">{emptyText}</option>
        {kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
      </Select>
      <p className="text-3xs text-ps-label mt-1">{hint}</p>
    </div>
  );
}

/** The payment code this deduction will carry on its statement, or why it has none yet: the server's words. Nothing before 01-04-2026. */
export function PaymentCodeNote({ explain }: { explain: DeductionExplain | undefined }) {
  const said = explain?.payment_code;
  if (!said || (!said.code && !said.gap)) return null;
  return (
    <p className={`text-2xs ${said.gap ? "text-state-attention bg-state-attention-surface rounded px-2 py-1" : "text-ps-body"}`}>
      {said.code ? `Payment code ${said.code} on the statement.` : ""}{said.assumption ? ` ${said.assumption}` : ""}{said.gap ?? ""}
    </p>
  );
}
