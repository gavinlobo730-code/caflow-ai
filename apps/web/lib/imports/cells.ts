/** What a spreadsheet cell holds, read by the readers every typed box uses. Shared by the importers written after `mappers.ts` (POST-B-213). */
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";

export type Cells = Record<string, string>;

export function words(v: string | undefined): string { return (v ?? "").trim(); }

/** A rupee cell as paise, null where it is not an amount. The rupee sign and spaces come off; commas are left for the one reader. */
export function amountIn(v: string | undefined): number | null {
  const text = words(v).replace(/[\s₹]/g, "");
  return text ? paiseFromRupeeInput(text) : null;
}

/** A calendar day as YYYY-MM-DD, null where it is not one ("2026-02-30" is not). */
export function dayIn(v: string | undefined): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(words(v));
  if (!m) return null;
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const at = new Date(Date.UTC(y, mo - 1, d));
  return at.getUTCFullYear() === y && at.getUTCMonth() === mo - 1 && at.getUTCDate() === d ? m[0] : null;
}

/** One of a list of choices, by its value or by the words a person uses for it, whatever its capitals. Null: none of them. */
export function choiceIn<K extends string>(v: string | undefined, choices: Record<K, readonly string[]>): K | null {
  const asked = words(v).toLowerCase().replace(/[\s_-]+/g, " ");
  return (Object.entries(choices) as [K, readonly string[]][]).find(([value, named]) => [value.replace(/_/g, " "), ...named].includes(asked))?.[0] ?? null;
}
