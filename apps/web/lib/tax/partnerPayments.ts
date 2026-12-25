/**
 * A firm's partners' salary and interest, typed for a goods-carriage client (the proviso to section 44AE(3), POST-A-863). This reads the
 * boxes and decides nothing: which part is deductible, and the limits, are the server's (`domain/income_tax/partner_payments`).
 */
import { bpsFromPercentInput, paiseFromRupeeInput } from "../money/rupeeInput.ts";

export interface PartnerRow { salary: string; working: boolean; interest: string; rate: string }

export const NEW_PARTNER: PartnerRow = { salary: "", working: true, interest: "", rate: "12" };

export type PartnerPaymentsBody = {
  partners: { remuneration_paise: number; is_working_partner: boolean; interest_paise: number; interest_rate_bps: number | null }[];
  book_profit_paise: number | null;
};

/** What to send, or the sentence saying which box cannot be read. A blank rate or book profit is sent as "not said", never as nil. */
export function partnerPaymentsBody(rows: PartnerRow[], bookProfit: string): { body: PartnerPaymentsBody } | { problem: string } {
  const partners: PartnerPaymentsBody["partners"] = [];
  for (const [i, r] of rows.entries()) {
    const salary = paiseFromRupeeInput(r.salary.trim() || "0");
    const interest = paiseFromRupeeInput(r.interest.trim() || "0");
    if (salary === null || salary < 0) return { problem: `Partner ${i + 1}: the salary must be an amount in rupees.` };
    if (interest === null || interest < 0) return { problem: `Partner ${i + 1}: the interest must be an amount in rupees.` };
    const rate = r.rate.trim() === "" ? null : bpsFromPercentInput(r.rate);
    if (r.rate.trim() !== "" && (rate === null || rate <= 0)) {
      return { problem: `Partner ${i + 1}: the rate of interest must be a percentage above 0, or left empty.` };
    }
    partners.push({ remuneration_paise: salary, is_working_partner: r.working, interest_paise: interest, interest_rate_bps: rate });
  }
  const profit = bookProfit.trim() === "" ? null : paiseFromRupeeInput(bookProfit);
  if (bookProfit.trim() !== "" && profit === null) return { problem: "The book profit must be an amount in rupees; type a loss with a minus sign." };
  return { body: { partners, book_profit_paise: profit } };
}
