/**
 * Freight, packing, insurance and other charges among an invoice's lines (POST-B-199).
 *
 * The rule is the server's (`apps/api/domain/gst/other_charges.py`): a charge is part of the value of the line it goes with (CGST Act s.2(30),
 * s.8(a), s.15(2)(c)), so it has that line's HSN or SAC code, GST rate and cess percentage and no quantity, product or unit of its own. The person
 * says which line where the lines are taxed differently; nothing here divides one charge between them.
 *
 * On screen a charge is a row whose code and rate are not typed. `followTheirLines` puts them on it from the line it goes with, so the totals, the
 * checks and the save all read an ordinary line.
 */
import type { InvoiceLineInput } from "./lineItemPayload.ts";
import { bpsFromPercentInput } from "../money/rupeeInput.ts";

export const CHARGE_KINDS = [
  { value: "freight", label: "Freight" },
  { value: "packing", label: "Packing" },
  { value: "insurance", label: "Insurance" },
  { value: "other", label: "Other charge" },
] as const;
export type ChargeKind = (typeof CHARGE_KINDS)[number]["value"];

export function chargeLabel(kind: string | null | undefined): string {
  return CHARGE_KINDS.find((k) => k.value === kind)?.label ?? "Charge";
}

/** What decides which line a charge can go with, on any editor's line. `goesWith` is the `_k` of a line, or absent until somebody chooses. */
type ChargeableLine = InvoiceLineInput & { _k: number; goesWith?: number | null };

function taxedAs(l: InvoiceLineInput): string {
  const cess = l.cessPercent?.trim() ? bpsFromPercentInput(l.cessPercent.trim()) ?? "?" : 0;
  return `${l.hsn_sac.trim()}|${l.gst_rate}|${cess}`;
}

/** Whether a row is a product line somebody has begun: a blank row is nothing to go with. */
const isALine = (l: InvoiceLineInput) => !l.chargeKind && (!!l.serviceCatalogueId || l.hsn_sac.trim() !== "" || l.rate.trim() !== "");

/** The lines a charge can go with, one for each different code, rate and cess: two lines taxed alike are one choice, because the tax and the return
 *  come out the same whichever is named. */
export function linesAChargeCanGoWith<L extends ChargeableLine>(lines: readonly L[]): { key: number; label: string }[] {
  const seen = new Set<string>();
  return lines.flatMap((l, i) => {
    if (!isALine(l) || seen.has(taxedAs(l))) return [];
    seen.add(taxedAs(l));
    return [{ key: l._k, label: `Line ${i + 1}: ${l.hsn_sac.trim() || "no HSN/SAC"}, ${l.gst_rate}%${l.cessPercent?.trim() ? ` and cess ${l.cessPercent.trim()}%` : ""}` }];
  });
}

/** The line this charge goes with: the one named, else the only one there is; null when the lines are taxed differently and none is named. */
export function lineItGoesWith<L extends ChargeableLine>(charge: L, lines: readonly L[]): L | null {
  const named = lines.find((l) => l._k === charge.goesWith && isALine(l));
  if (named) return named;
  const choices = linesAChargeCanGoWith(lines);
  return choices.length === 1 ? lines.find((l) => l._k === choices[0].key) ?? null : null;
}

/** Every line, each charge taking what it is taxed as from the line it goes with. */
export function followTheirLines<L extends ChargeableLine>(lines: readonly L[]): L[] {
  if (!lines.some((l) => l.chargeKind)) return [...lines];
  return lines.map((l) => {
    if (!l.chargeKind) return l;
    const own = { ...l, qty: "1", unit: "", serviceCatalogueId: null, salesOrderLineId: null, cessPerUnit: undefined };
    const goods = lineItGoesWith(l, lines);
    // Undecided, it has no code and no rate: the 18% a new row starts at would be shown and added up as if somebody had chosen it.
    return goods ? { ...own, hsn_sac: goods.hsn_sac, gst_rate: goods.gst_rate, cessPercent: goods.cessPercent } : { ...own, hsn_sac: "", gst_rate: 0, cessPercent: undefined };
  });
}

/** Why the charges cannot be saved as they stand, or null. A charge with no amount typed is an empty row and is not saved. */
export function chargesProblem<L extends ChargeableLine>(lines: readonly L[]): string | null {
  for (const [i, l] of lines.entries()) {
    if (!l.chargeKind || l.rate.trim() === "" || lineItGoesWith(l, lines)) continue;
    const what = `${chargeLabel(l.chargeKind)} on line ${i + 1}`;
    return linesAChargeCanGoWith(lines).length === 0
      ? `${what} goes with what is sold: add the product or service line first.`
      : `Say which line ${what.toLowerCase()} goes with. The lines are taxed at different rates, and it is taxed as the one it goes with. To divide it between them, add a charge for each.`;
  }
  return null;
}

/** Stored lines back on screen: each charge names the first ordinary line it is taxed as, which is the one the server matched it with. */
export function withTheLineEachGoesWith<L extends ChargeableLine>(lines: readonly L[]): L[] {
  return lines.map((l) => (l.chargeKind ? { ...l, goesWith: lines.find((x) => !x.chargeKind && taxedAs(x) === taxedAs(l))?._k ?? null } : l));
}
