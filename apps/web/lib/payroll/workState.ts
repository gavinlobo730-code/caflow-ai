/** The State an employee works in, as the one employee form asks it (POST-A-996). Every State, and what payroll works out there, is the server's
 *  (domain/payroll/work_state): nothing here decides whether a tax is owed. */
import type { Answer, Data } from "../api/contract.ts";

type LeftOut = Answer<"POST /api/payroll/employees", "lwf_left_out_as">;

export type WorkState = Data<"GET /api/payroll/work-states">["states"][number];
/** What payroll does about one levy in a State (`models/payroll_answers`). `not_built`: it is, or may be, owed and nothing is deducted. */
export type StateLevy = WorkState["professional_tax"];

/** What the form sends of the State. `charged` is unticked for a person the State's Act leaves out. A State on file is corrected and never removed. */
export function workStateFields(state: string, charged: boolean): { pt_state?: string; pt_applicable: boolean } {
  return state ? { pt_state: state, pt_applicable: charged } : { pt_applicable: false };
}

/** What the form sends of the Labour Welfare Fund: a reason only where the employee's State has it, and nothing at all for somebody who never had one.
 *  While the States could not be read (`known` null) nothing is sent, so what is on file stays. */
export function welfareFundFields(
  known: WorkState | null, value: string, stored?: { lwf_left_out_as?: string | null } | null,
): { lwf_left_out_as?: LeftOut | null } {
  if (!known) return {};
  const offered = known.labour_welfare_fund.leaves_out.find(reason => reason.value === value);
  if (offered) return { lwf_left_out_as: offered.value as LeftOut };
  return stored?.lwf_left_out_as ? { lwf_left_out_as: null } : {};
}
