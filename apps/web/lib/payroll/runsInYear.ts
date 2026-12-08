// How many of a client's payroll runs fall in one financial year (POST-A-686).
//
// The client Payroll page's card said "Runs This Year" and counted every run the client ever had: 14 on the demo company on
// 7-12-2026 (IST), whose runs began in October 2025, where FY 2026-27 had 8. A run belongs to the financial year of its WAGE
// MONTH ("YYYY-MM"), taken through the one financial-year helper, and a run whose month cannot be read belongs to no year
// (the helper answers "the current year" for text it cannot read, which would count it here).
import { financialYearOfMonth } from "../dates/periods.ts";

const WAGE_MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;

export function runsInFinancialYear(runs: ReadonlyArray<{ month?: string | null }>, financialYear: string): number {
  return runs.filter((r) => WAGE_MONTH.test(String(r.month ?? "")) && financialYearOfMonth(r.month) === financialYear).length;
}
