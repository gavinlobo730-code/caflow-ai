/** What the practice's running engagements bring in over a year, by how often each is charged (POST-A-998).
 *
 *  `fee_engagements.billing_cycle` holds Monthly, Quarterly, Half-Yearly, Annually or One-time, or nothing where nobody recorded it. The screen looked for "Annual",
 *  a word the column cannot hold, so every yearly fee counted as nil, and a half-yearly one was on no row and in no total. */

const TIMES_A_YEAR = { Monthly: 12, Quarterly: 4, "Half-Yearly": 2, Annually: 1 } as const;
export type RecurringCycle = keyof typeof TIMES_A_YEAR;
export type BillingCycle = RecurringCycle | "One-time";
export const RECURRING_CYCLES = Object.keys(TIMES_A_YEAR) as RecurringCycle[];
export const BILLING_CYCLES: readonly BillingCycle[] = [...RECURRING_CYCLES, "One-time"];

export interface RecurringFees {
  rows: { cycle: RecurringCycle; paise: number; count: number }[];
  aYearPaise: number;
  /** Engagements whose record does not say how often they are charged: in no row and not in the year's total. */
  notRecorded: number;
}

export function recurringFees(engagements: readonly { billing_cycle: BillingCycle | null; fee_paise: number }[]): RecurringFees {
  const rows = RECURRING_CYCLES.map((cycle) => {
    const of = engagements.filter((e) => e.billing_cycle === cycle);
    return { cycle, paise: of.reduce((sum, e) => sum + e.fee_paise, 0), count: of.length };
  });
  return {
    rows,
    aYearPaise: rows.reduce((sum, r) => sum + r.paise * TIMES_A_YEAR[r.cycle], 0),
    notRecorded: engagements.filter((e) => !e.billing_cycle).length,
  };
}
