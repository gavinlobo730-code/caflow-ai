/**
 * The improvements made to an asset, one row each with the financial year it was made (IT Act §48, Explanation (iv): an improvement is indexed from
 * the year it took place). A row whose year nobody has said is sent without one, and the server asks for it where the tax turns on it.
 */
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";
import { shiftFY } from "../dates/periods.ts";

export interface ImprovementRow { key: number; cost_rs: string; financial_year: string }
export interface ImprovementIn { cost_paise: number; financial_year: string | null }

let lastKey = 0;
export const blankImprovement = (): ImprovementRow => ({ key: ++lastKey, cost_rs: "", financial_year: "" });

/** What is sent, or null where an amount cannot be read. A row with no amount is not an improvement. */
export function improvementsToSend(rows: readonly ImprovementRow[]): ImprovementIn[] | null {
  const sent: ImprovementIn[] = [];
  for (const r of rows) {
    if (!r.cost_rs.trim()) continue;
    const cost_paise = paiseFromRupeeInput(r.cost_rs);
    if (cost_paise === null) return null;
    if (cost_paise > 0) sent.push({ cost_paise, financial_year: r.financial_year || null });
  }
  return sent;
}

export const improvementTotalPaise = (sent: readonly ImprovementIn[] | null): number => (sent ?? []).reduce((sum, i) => sum + i.cost_paise, 0);

/** The index's base year: nothing spent before 1 April 2001 counts as an improvement (§55(1)(b)). */
const FIRST_YEAR = "2001-02";

/** The years an improvement can fall in: from the year of purchase, or 2001-02 where that is later, to the year of sale. None until both dates are known. */
export function improvementYears(purchaseFY: string, saleFY: string): string[] {
  if (!purchaseFY || !saleFY) return [];
  const years: string[] = [];
  for (let fy = purchaseFY > FIRST_YEAR ? purchaseFY : FIRST_YEAR; fy <= saleFY && years.length < 100; fy = shiftFY(fy, 1)) years.push(fy);
  return years;
}
