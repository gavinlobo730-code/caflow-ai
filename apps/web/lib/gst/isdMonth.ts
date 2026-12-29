/** Small readings of an Input Service Distributor's month for its screen (POST-B-102). No figure is worked out here: the server shares the credit. */
import { monthEndsPassed } from "../dates/periods.ts";
import { formatPaise } from "../money/format.ts";
import type { Heads, IsdRecipient } from "../api/isd";

const NAMES = [["igst_paise", "Integrated"], ["cgst_paise", "Central"], ["sgst_paise", "State"], ["cess_paise", "Cess"]] as const;

export function headsTotal(h: Heads): number {
  return h.igst_paise + h.cgst_paise + h.sgst_paise + h.cess_paise;
}

/** "Integrated ₹5,400.00" or "Central ₹45.00, State ₹45.00"; nothing where every head is nil. */
export function headsInWords(h: Partial<Heads>): string {
  return NAMES.filter(([k]) => (h[k] ?? 0) !== 0).map(([k, name]) => `${name} ${formatPaise(h[k] ?? 0)}`).join(", ");
}

/** "2026-05-31" as the return period it is in: "052026". */
export function periodOfDay(day: string): string {
  return `${day.slice(5, 7)}${day.slice(0, 4)}`;
}

/** The months a person may open, the one now running first and then those that have ended. */
export function monthsToOpen(today: string, howMany = 24): string[] {
  const [year, month, day] = today.split("-").map(Number);
  return [periodOfDay(today), ...monthEndsPassed(howMany, new Date(year, month - 1, day)).map(periodOfDay)].filter((p, i, all) => all.indexOf(p) === i);
}

/** The months after this one, for a correction, which goes in a later return (Rule 39(2)). The nearest first. */
export function monthsAfter(period: string, months: readonly string[]): string[] {
  const order = (p: string) => p.slice(2) + p.slice(0, 2);
  return months.filter((p) => order(p) > order(period)).sort((a, b) => order(a).localeCompare(order(b)));
}

/** Who a service was used by, in words: a name for each, or everyone. */
export function usedByInWords(usedBy: readonly string[] | null, recipients: readonly Pick<IsdRecipient, "key" | "name">[]): string | null {
  if (usedBy === null) return null;
  if (usedBy.length === 0) return "Everyone";
  return usedBy.map((k) => recipients.find((r) => r.key === k)?.name ?? k).join(", ");
}

/** The day to offer for a month's documents: its last, or today while it is still running. */
export function dayToOffer(period: string, today: string): string {
  const year = Number(period.slice(2)), month = Number(period.slice(0, 2));
  const last = `${period.slice(2)}-${period.slice(0, 2)}-${String(new Date(Date.UTC(year, month, 0)).getUTCDate()).padStart(2, "0")}`;
  return last > today ? today : last;
}
