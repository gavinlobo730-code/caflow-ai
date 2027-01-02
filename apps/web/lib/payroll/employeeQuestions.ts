/** What a person has to say of an employee before they are saved (POST-A-998). The form used to start at HRA 40%, dearness allowance 10%, no provident fund, no ESI and a
 *  member of the pension scheme, and saved whichever of them nobody had looked at. The server asks the last of these itself (`pf_terms.membership_not_said`); the two
 *  percentages and the two funds are figures it has no way to tell from a value somebody chose. */
export type AskedOfAnEmployee = {
  hra_percent: string; da_percent: string;
  pf_applicable: boolean | null; esi_applicable: boolean | null; eps_eligible: boolean | null;
};

/** The first thing not said yet, as a sentence for the form, or null. On an edit only the two percentages are asked here: the rest is on file, and what a change newly needs
 *  the server asks. */
export function employeeQuestion(f: AskedOfAnEmployee, isEdit = false): string | null {
  if (!f.hra_percent.trim() || !f.da_percent.trim()) return "Give HRA and dearness allowance as a percentage of basic pay, 0 where there is none.";
  if (isEdit) return null;
  if (f.pf_applicable === null) return "Say whether provident fund is deducted for this employee.";
  if (f.pf_applicable && f.eps_eligible === null) return "Say whether this employee is a member of the Employees' Pension Scheme.";
  if (f.esi_applicable === null) return "Say whether ESI is deducted for this employee.";
  return null;
}
