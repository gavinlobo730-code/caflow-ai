/** What the employee form records about a Tamil Nadu employee's professional tax (POST-A-885).
 *
 *  There the city or town charges the tax and not the State, so the form asks where the employee works. For Greater Chennai the tax goes by LAST year's
 *  average half-yearly income: the payslips here give it for somebody paid here for the whole of that year, and the CA states it for anybody else.
 *
 *  Nothing is worked out here. The bands, the months it is taken in and what is asked when the income is not known are the server's
 *  (domain/payroll/greater_chennai). */
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";

export const TAMIL_NADU = "TN";

export type LocalBody = "" | "greater_chennai" | "elsewhere";

export interface ChennaiForm {
  body: LocalBody;
  /** Rupees, as typed; blank means "read it from the payslips". */
  income: string;
  /** The financial year that income is of. */
  year: string;
}

export interface ChennaiRecord {
  pt_local_body?: string | null;
  pt_half_yearly_income_paise?: number | null;
  pt_half_yearly_income_fy?: string | null;
}

export type ChennaiFields = {
  pt_local_body?: Exclude<LocalBody, ""> | null;
  pt_half_yearly_income_paise?: number | null;
  pt_half_yearly_income_fy?: string | null;
};

const NONE: ChennaiFields = { pt_local_body: null, pt_half_yearly_income_paise: null, pt_half_yearly_income_fy: null };

/** What the form sends, or the sentence it stops on. An employee outside Tamil Nadu who never had any of it sends nothing. */
export function chennaiFields(state: string, form: ChennaiForm, stored?: ChennaiRecord | null): { fields: ChennaiFields } | { problem: string } {
  const recorded = stored?.pt_local_body != null || stored?.pt_half_yearly_income_paise != null;
  if (state !== TAMIL_NADU || form.body === "") return { fields: recorded ? NONE : {} };
  if (form.body === "elsewhere" || form.income.trim() === "") return { fields: { ...NONE, pt_local_body: form.body } };
  const paise = paiseFromRupeeInput(form.income);
  if (paise === null) return { problem: "Average half-yearly income is not a number — type numbers only (it may be grouped like 1,25,000)." };
  return { fields: { pt_local_body: form.body, pt_half_yearly_income_paise: paise, pt_half_yearly_income_fy: form.year } };
}
