/**
 * Pure arithmetic for splitting ONE bank line across several GL accounts
 * (Tier 1.2). No framework or browser imports, so it is unit-testable under
 * `node --test` — see splitLegs.test.ts.
 *
 * THE INVARIANT THIS SERVES
 *   The legs must sum EXACTLY to what the bank moved. Not "close enough", not
 *   "with a rounding line": a bank debited a specific number of paise, and a
 *   journal that does not account for every one of them either does not balance
 *   or hides the difference in whichever account was last in the list.
 *   domain/banking/splits refuses anything else and the replace RPC refuses it
 *   again inside the transaction; this is the same rule computed in the browser
 *   so the reader watches the gap close instead of meeting it on Save.
 *
 * INTEGER PAISE
 *   The reader types rupees. Every total here is computed in paise, and the
 *   conversion rounds once, at the point of conversion — `sum(amounts) * 100`
 *   would let three legs of 1/3 of a rupee drift off the total.
 *
 * WHY THE REASONS ARE CODES, NOT SENTENCES
 *   So this module needs no formatter, and so the sentence and the disabled
 *   button can be driven from ONE decision. The component renders the words.
 */
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";

export interface SplitLeg {
  /** Stable only within the editor; the server keys splits by sequence. */
  key: string;
  account_id: string;
  /** Rupees as typed. "" means not filled in yet — which is not zero. */
  amount: string;
  narration: string;
  /** The GST inside this part's amount, where somebody said (POST-B-230). Absent is "nobody said", which is not 0%. */
  gst?: PartGst;
  /** The cost centre this part belongs to (POST-A-965). */
  costCentreId?: string;
}

/** What the screen holds about one part's GST: the rate as the select holds it, and the facts the return needs beside it. */
export interface PartGst {
  rateBps: string;
  /** null: nobody has said which GST it is, and a part with tax is refused until somebody does (POST-A-998). */
  interstate: boolean | null;
  blockedClause: string | null;
  placeOfSupply: string | null;
  recipientClass: string | null;
}

export const NO_PART_GST: PartGst = { rateBps: "", interstate: null, blockedClause: null, placeOfSupply: null, recipientClass: null };

/** The GST keys of one part as the server takes them: nothing where nobody said, and the facts only beside a rate above nil. */
export function partGstBody(gst: PartGst | undefined): Record<string, number | boolean | string> {
  if (!gst || gst.rateBps === "") return {};
  const bps = Number(gst.rateBps);
  if (bps === 0) return { gst_rate_bps: 0 };
  return {
    gst_rate_bps: bps, ...(gst.interstate === null ? {} : { gst_is_interstate: gst.interstate }),
    ...(gst.blockedClause ? { gst_credit_blocked_clause: gst.blockedClause } : {}),
    ...(gst.interstate && gst.placeOfSupply ? { gst_place_of_supply: gst.placeOfSupply } : {}),
    ...(gst.interstate && gst.recipientClass ? { gst_recipient_class: gst.recipientClass } : {}),
  };
}

/** A stored part's GST back into the form: null on the row is "nobody said", so the select stays on its empty choice. */
export function partGstOf(row: { gst_rate_bps?: number | null; gst_is_interstate?: boolean | null; gst_credit_blocked_clause?: string | null;
                                 gst_place_of_supply?: string | null; gst_recipient_class?: string | null }): PartGst {
  return {
    rateBps: row.gst_rate_bps === null || row.gst_rate_bps === undefined ? "" : String(row.gst_rate_bps),
    interstate: row.gst_rate_bps ? !!row.gst_is_interstate : null, blockedClause: row.gst_credit_blocked_clause ?? null,
    placeOfSupply: row.gst_place_of_supply ?? null, recipientClass: row.gst_recipient_class ?? null,
  };
}

/** Rupees as typed → integer paise, or null when the text is not an amount.
 *  Commas and surrounding space are tolerated because Indian amounts get pasted
 *  in as "1,00,000.00"; blank is 0, which is a row not started yet.
 *
 *  This was `Math.round(Number(cleaned) * 100)`. Number() is not a rupee
 *  parser: "1e3" is 1000, "0x10" is 16, and "Infinity" is Infinity — each of
 *  which became a leg posted to the general ledger, since the legs sum
 *  correctly and the modal only ever asked whether they tied. `Math.round`
 *  also swallowed a third decimal, so "33.333" became ₹33.33 with no notice.
 *  Text that is not an amount is now null and `splitBlock` refuses it by name,
 *  rather than being reported as a non-positive leg — which is a different
 *  mistake with a different fix. */
export function rupeesToPaise(v: string): number | null {
  return paiseFromRupeeInput(String(v).replace(/[\s₹]/g, ""));
}

/** The legs the reader has actually started. A blank row at the bottom is an
 *  invitation, not an error, so it must not count towards "at least two" or
 *  towards the total. */
export function filledLegs(legs: SplitLeg[]): SplitLeg[] {
  return legs.filter((l) => l.account_id !== "" || l.amount.trim() !== "");
}

/** What is left to allocate. Positive = short, negative = over-allocated.
 *  Mirrors domain/banking/splits.unallocated_paise, so the figure on screen is
 *  the figure the server would refuse on. */
export function unallocatedPaise(legs: SplitLeg[], amountPaise: number): number {
  // An unreadable leg contributes nothing here; `splitBlock` refuses it before
  // the figure this returns is ever shown as the gap to close.
  return amountPaise - legs.reduce((sum, l) => sum + (rupeesToPaise(l.amount) ?? 0), 0);
}

export type SplitBlock =
  | { code: "no-amount" }
  | { code: "too-few" }
  | { code: "no-ledger" }
  | { code: "unreadable" }
  | { code: "non-positive" }
  | { code: "short"; paise: number }
  | { code: "over"; paise: number };

/**
 * Why this allocation cannot be saved yet, or null when it can.
 *
 * Ordered so the reader is told the most basic thing wrong first: a half-filled
 * row should say "every line needs a ledger", not quote an unallocated figure
 * computed from it.
 */
export function splitBlock(legs: SplitLeg[], amountPaise: number): SplitBlock | null {
  if (amountPaise <= 0) return { code: "no-amount" };
  const filled = filledLegs(legs);
  // One "split" is an ordinary posting — MIN_SPLITS in domain/banking/splits.
  if (filled.length < 2) return { code: "too-few" };
  if (filled.some((l) => l.account_id === "")) return { code: "no-ledger" };
  // Before anything is compared: a leg whose amount is not an amount. Saying
  // "every line needs a positive amount" about "1,00,000" is wrong advice —
  // the figure IS positive, it is the reading of it that failed.
  if (filled.some((l) => rupeesToPaise(l.amount) === null)) return { code: "unreadable" };
  // A negative or zero leg would let the total look right while describing a
  // movement the bank never made. Direction comes from the bank line, not from
  // the sign of a split.
  if (filled.some((l) => (rupeesToPaise(l.amount) ?? 0) <= 0)) return { code: "non-positive" };

  const left = unallocatedPaise(filled, amountPaise);
  if (left > 0) return { code: "short", paise: left };
  if (left < 0) return { code: "over", paise: -left };
  return null;
}

/** What to put on the leg the reader asked to absorb the remainder — the
 *  arithmetic they would otherwise do on the last row, which is exactly where
 *  paise go missing. Returns null when there is nothing left to give it. */
export function takeTheRestPaise(legs: SplitLeg[], key: string, amountPaise: number): number | null {
  const others = legs.filter((l) => l.key !== key);
  const rest = amountPaise - others.reduce((s, l) => s + (rupeesToPaise(l.amount) ?? 0), 0);
  return rest > 0 ? rest : null;
}
