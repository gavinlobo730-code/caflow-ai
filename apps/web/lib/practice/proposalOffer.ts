import type { Answer } from "../api/contract.ts";
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";
import { formatPaise } from "../money/format.ts";

/** How often a fee is charged, as the server stores it and as a choice reads. */
type HowOften = Answer<"POST /api/lifecycle/proposals", "how_often">;
export const HOW_OFTEN: readonly { value: HowOften; label: string; after: string }[] = [
  { value: "monthly", label: "Every month", after: "every month" }, { value: "quarterly", label: "Every quarter", after: "every quarter" },
  { value: "annual", label: "Every year", after: "every year" }, { value: "one_time", label: "Once", after: "once" },
];

export interface OfferRow { name: string; detail: string; fee: string; howOften: string }
export interface Offer { id: string; name: string | null; detail?: string | null; fee_paise: number; how_often: string | null }

type OfferBody =
  | { total_value_paise: number; how_often: HowOften }
  | { options: { name: string; detail: string | null; fee_paise: number; how_often: HowOften }[] };

/** What is sent for the prices typed, or the sentence that says which one is not finished. One price is the proposal's fee; several are options. */
export function readOffer(rows: readonly OfferRow[]): { ok: true; body: OfferBody } | { ok: false; sentence: string } {
  const several = rows.length > 1, read = [];
  for (const [i, row] of rows.entries()) {
    const which = several ? `Option ${i + 1}: ` : "", fee = paiseFromRupeeInput(row.fee);
    if (several && !row.name.trim()) return { ok: false, sentence: `${which}give it a name.` };
    if (fee === null || fee <= 0) return { ok: false, sentence: `${which}${several ? "t" : "T"}ype the fee as an amount in rupees.` };
    const often = HOW_OFTEN.find((h) => h.value === row.howOften)?.value;
    if (!often) return { ok: false, sentence: `${which}${several ? "s" : "S"}ay how often the fee is charged.` };
    read.push({ name: row.name.trim(), detail: row.detail.trim() || null, fee_paise: fee, how_often: often });
  }
  return several ? { ok: true, body: { options: read } } : { ok: true, body: { total_value_paise: read[0].fee_paise, how_often: read[0].how_often } };
}

/** "₹5,000 every month", as the list shows a fee; the amount alone where the proposal does not say how often. */
export function feeWords(feePaise: number | null | undefined, howOften: string | null | undefined): string {
  const each = HOW_OFTEN.find((h) => h.value === howOften)?.after;
  return `${formatPaise(feePaise ?? 0)}${each ? ` ${each}` : ""}`;
}
