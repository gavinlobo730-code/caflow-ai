/** What a payslip takes beside PF, ESI, professional tax and TDS: a loan's recovery, the State's Labour Welfare Fund (POST-A-934) and the client's own
 *  deductions (POST-A-086). Read off the slip and never worked out here. A table with only the four columns showed a net its row did not add up to. */
export type OtherDeductionsSlip = { loan_recovery_paise?: number; lwf_employee_paise?: number; own_deductions_paise?: number };

const KINDS: [keyof OtherDeductionsSlip, string][] = [
  ["loan_recovery_paise", "loan"], ["lwf_employee_paise", "Labour Welfare Fund"], ["own_deductions_paise", "the client's own deductions"],
];

const sum = (of: OtherDeductionsSlip | OtherDeductionsSlip[], key: keyof OtherDeductionsSlip): number =>
  (Array.isArray(of) ? of : [of]).reduce((total, slip) => total + (slip[key] ?? 0), 0);

export function otherDeductionsOf(of: OtherDeductionsSlip | OtherDeductionsSlip[]): number {
  return KINDS.reduce((total, [key]) => total + sum(of, key), 0);
}

/** What the figure is, or "" for nil. */
export function otherDeductionWords(of: OtherDeductionsSlip | OtherDeductionsSlip[]): string {
  const words = KINDS.filter(([key]) => sum(of, key)).map(([, word]) => word);
  return words.length < 3 ? words.join(" and ") : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}
