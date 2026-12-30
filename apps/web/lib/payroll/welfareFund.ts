import type { Answer } from "../api/contract.ts";

type LeftOut = Answer<"POST /api/payroll/employees", "lwf_left_out_as">;

/** Who each State's Labour Welfare Fund Act leaves out (POST-A-934), as the employee form offers it. The values and their words are the server's
 *  (domain/payroll/lwf.ACTS); apps/api/tests/test_the_labour_welfare_fund_is_taken_in_the_months_the_acts_name.py holds this list to them. */
export const LEFT_OUT_OF_THE_FUND: Record<string, { value: LeftOut; label: string }[]> = {
  MH: [
    { value: "manager", label: "Employed mainly in a managerial capacity" },
    { value: "supervisor", label: "A supervisor drawing over Rs 3,500 a month, or whose work is mainly managerial" },
    { value: "apprentice", label: "An apprentice under the Apprentices Act, 1961" },
  ],
  KA: [{ value: "other_work", label: "Work that is neither skilled or unskilled, manual nor clerical" }],
};

/** What the form sends: a reason only where the employee's State has it, and nothing at all for somebody who never had one. */
export function welfareFundFields(state: string, value: string, stored?: { lwf_left_out_as?: string | null } | null): { lwf_left_out_as?: LeftOut | null } {
  const offered = (LEFT_OUT_OF_THE_FUND[state] ?? []).find(reason => reason.value === value);
  if (offered) return { lwf_left_out_as: offered.value };
  return stored?.lwf_left_out_as ? { lwf_left_out_as: null } : {};
}
