/** What a payslip takes beside PF, ESI, professional tax and TDS: a loan's recovery and the State's Labour Welfare Fund (POST-A-934). Read off the slip and
 *  never worked out here. A table with only the four columns showed a net its row did not add up to. */
export type OtherDeductionsSlip = { loan_recovery_paise?: number; lwf_employee_paise?: number };

const sum = (of: OtherDeductionsSlip | OtherDeductionsSlip[], key: keyof OtherDeductionsSlip): number =>
  (Array.isArray(of) ? of : [of]).reduce((total, slip) => total + (slip[key] ?? 0), 0);

export function otherDeductionsOf(of: OtherDeductionsSlip | OtherDeductionsSlip[]): number {
  return sum(of, "loan_recovery_paise") + sum(of, "lwf_employee_paise");
}

/** What the figure is, or "" for nil. */
export function otherDeductionWords(of: OtherDeductionsSlip | OtherDeductionsSlip[]): string {
  return [sum(of, "loan_recovery_paise") ? "loan" : "", sum(of, "lwf_employee_paise") ? "Labour Welfare Fund" : ""].filter(Boolean).join(" and ");
}
