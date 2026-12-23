/**
 * How the AI usage screen reads a typed limit and writes a count, shared by the firm's allowance and the limits on one person or one feature.
 * Nothing here judges a figure: what a limit may be, including that zero is not one, is the server's (`domain/ai/budget.py`).
 */
import { plainDecimalText } from "@/lib/money/rupeeInput";

const COUNT = new Intl.NumberFormat("en-IN");

/** A count as the Indian grouping writes it; a figure nobody holds is a dash, never 0. */
export function count(n: number | null | undefined): string {
  return typeof n === "number" && Number.isFinite(n) ? COUNT.format(n) : "—";
}

export type Parsed = { ok: true; value: number | null } | { ok: false };

/** Text to "no limit" (blank), a whole number, or refused. It judges nothing about the
 *  size: the server owns what a limit may be, including that zero is not one. */
export function parseLimit(text: string): Parsed {
  // Grouping is read by the one reader (1,00,000 or 1,000,000), so a comma in a place nobody writes one is refused and not removed (POST-A-570).
  const t = plainDecimalText(text.replace(/\s/g, ""));
  if (t === null) return { ok: false };
  if (t === "") return { ok: true, value: null };
  if (!/^[0-9]+$/.test(t)) return { ok: false };
  const n = Number(t);
  return Number.isSafeInteger(n) ? { ok: true, value: n } : { ok: false };
}

/** The level at which the Partners are told: blank is no notice; "80" and "80%" are the same. A percentage never takes grouping. */
export function parseLevel(text: string): Parsed {
  const t = text.replace(/[\s%]/g, "");
  if (t === "") return { ok: true, value: null };
  return /^[0-9]{1,3}$/.test(t) ? { ok: true, value: Number(t) } : { ok: false };
}

export const NOT_A_LIMIT = "A limit is a whole number, like 5,000,000. Leave a box empty for no limit.";
