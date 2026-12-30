/**
 * What the fixed-deposit form sends about the maturity amount.
 *
 * THE RECEIPT IS THE DOCUMENT OF RECORD: an amount typed from it is stored as typed. Where the receipt gives the terms and not the amount, the
 * SERVER works it out from the terms the person states (`domain/loans/deposit_maturity.py`). Where neither is given the amount is not known, and
 * the register says so. This file held a browser estimate by annual compounding, which is no bank's rule, until 24-12-2026 (POST-A-266).
 */
import type { Answer } from "../api/contract.ts";
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";

export type InterestTerms = "paid_out" | "at_maturity" | "compounded";
export type DaysLeft = "simple_365" | "simple_actual" | "none";

export type ReceiptAmount = { ok: true; paise: number | null } | { ok: false; error: string };

/** The amount typed off the receipt: null where the box is blank; refused in words where it is not an amount or is below the principal (a
 *  deposit that returns less than was placed was closed early or is a mistake, and is not a maturity amount). */
export function receiptAmount(text: string, principalPaise: number): ReceiptAmount {
  const typed = text.replace(/[\s₹]/g, "");
  if (typed === "") return { ok: true, paise: null };
  const paise = paiseFromRupeeInput(typed);
  if (paise === null || paise <= 0) {
    return { ok: false, error: "The maturity amount on the receipt must be an amount in rupees, e.g. 107186.50." };
  }
  if (paise < principalPaise) {
    return {
      ok: false,
      error: "The maturity amount is below the principal. If the deposit was closed early, leave this box blank and say so in the notes.",
    };
  }
  return { ok: true, paise };
}

/** The terms as the server takes them. A term the choice above it makes meaningless is sent as null, not as what was picked before. */
type Compounding = Answer<"POST /api/accounting/fixed-deposits", "compounding_months">;

export function termsToSend(form: { interest_terms: string; compounding_months: string; days_left_terms: string }): {
  interest_terms: InterestTerms | null; compounding_months: Compounding | null; days_left_terms: DaysLeft | null;
} {
  const terms = (form.interest_terms || null) as InterestTerms | null;
  return {
    interest_terms: terms,
    compounding_months: terms === "compounded" && form.compounding_months ? (Number(form.compounding_months) as Compounding) : null,
    days_left_terms: terms === null || terms === "paid_out" ? null : ((form.days_left_terms || null) as DaysLeft | null),
  };
}

/** Whose figure a stored maturity amount is, in the register's words. A row that does not say is never called the receipt's. */
export function maturityBasis(row: { maturity_amount_paise?: number | null; maturity_amount_is_estimate?: boolean | null }): "receipt" | "terms" | "unknown" {
  if (row.maturity_amount_paise === null || row.maturity_amount_paise === undefined) return "unknown";
  return row.maturity_amount_is_estimate === false ? "receipt" : "terms";
}
