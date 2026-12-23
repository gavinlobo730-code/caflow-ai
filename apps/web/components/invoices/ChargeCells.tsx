"use client";

/** The cells of a line that charges freight, packing or insurance (POST-B-199): what it is, and the line it is taxed as. The rule is
 *  `lib/invoices/charges.ts`, and the server's behind it. */
import { CHARGE_KINDS, lineItGoesWith, linesAChargeCanGoWith, type ChargeKind } from "@/lib/invoices/charges";
import type { InvoiceLine } from "@/lib/invoices/gst";

const box = "w-full px-1 py-1 border border-ps-border rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-brand text-xs text-ps-body disabled:bg-ps-bg disabled:text-ps-hint";

export function ChargeKindSelect({ value, onChange, disabled, ariaLabel }: {
  value: ChargeKind; onChange: (kind: ChargeKind) => void; disabled?: boolean; ariaLabel: string;
}) {
  return (
    <select value={value} disabled={disabled} aria-label={ariaLabel} onChange={(e) => onChange(e.target.value as ChargeKind)} className={box}>
      {CHARGE_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
    </select>
  );
}

type Row = InvoiceLine & { _k: number };

/** The code of the line the charge goes with; a choice of line only where the lines are taxed differently. */
export function ChargeGoesWith({ charge, lines, onChange, disabled, ariaLabel }: {
  charge: Row; lines: Row[]; onChange: (key: number | null) => void; disabled?: boolean; ariaLabel: string;
}) {
  const choices = linesAChargeCanGoWith(lines);
  const goods = lineItGoesWith(charge, lines);
  if (disabled || choices.length < 2) return <span className="block px-1 text-ps-label">{goods?.hsn_sac || "—"}</span>;
  // Two lines taxed alike are one choice, so the one named may stand for the other.
  const chosen = goods && choices.find((c) => lineItGoesWith({ ...charge, goesWith: c.key }, lines)?.hsn_sac === goods.hsn_sac
    && lines.find((l) => l._k === c.key)?.gst_rate === goods.gst_rate
    && (lines.find((l) => l._k === c.key)?.cessPercent ?? "") === (goods.cessPercent ?? ""));
  return (
    <select value={chosen ? String(chosen.key) : ""} aria-label={ariaLabel} className={box}
      onChange={(e) => onChange(e.target.value === "" ? null : Number.parseInt(e.target.value, 10))}>
      <option value="">Goes with…</option>
      {choices.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
    </select>
  );
}

export function ChargesNote() {
  return (
    <p className="mt-2 text-xs text-ps-label">
      Freight, packing and insurance charged with a supply are part of its value, so each is taxed as the line it goes with (CGST Act sections
      2(30), 8(a) and 15(2)(c)) and adds no quantity to the return. Transport sold under a contract of its own is a separate service: enter it as
      an ordinary line.
    </p>
  );
}
