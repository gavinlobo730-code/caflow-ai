/** One §80G donation as the form holds it. Every field is a fact about the
 *  DONEE, not a preference: §80G's four categories are the product of the
 *  percentage and whether the qualifying limit applies, and §80G(5D) bars a
 *  cash donation over ₹2,000 outright. `paidInCash` is tri-state — "" is "the
 *  CA did not say", which the engine allows with a warning, because a zero for
 *  "paid by cheque" and a zero for "nobody stated the mode" are not the same
 *  answer. */
export interface DonationRow {
  description: string;
  amount: string;
  pct: number;
  subjectToLimit: boolean;
  paidInCash: "" | "yes" | "no";
}
