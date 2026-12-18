/**
 * The wage months a salary challan may name (POST-A-267): the three months of the quarter it is recorded for, of its financial year,
 * and the three months before it (POST-A-745), whose salary paid in this quarter had its tax deducted in this quarter.
 *
 * The server decides everything that matters: which sections are salary (it serves `salary` on each challan section), that the
 * month lies inside the challan's own quarter or the three months before (it refuses one that does not, in words), and what the
 * month closes on the compliance calendar. This only lists the calendar months those two quarters of an April-to-March year span,
 * so the choice offered is never one the server would refuse. A label that is not a financial year or a quarter that is not
 * Q1-Q4 offers nothing.
 */
import { formatMonthYear } from "../dates/format.ts";

const FIRST_MONTH: Record<string, number> = { Q1: 4, Q2: 7, Q3: 10, Q4: 1 };

export interface WageMonthChoice { value: string; label: string }

export function wageMonthsOfQuarter(financialYear: string, quarter: string): WageMonthChoice[] {
  const m = /^(\d{4})-\d{2,4}$/.exec(financialYear.trim());
  const first = FIRST_MONTH[quarter];
  if (!m || first === undefined) return [];
  const year = Number(m[1]) + (quarter === "Q4" ? 1 : 0);
  const own = [0, 1, 2].map((i) => {
    const value = `${year}-${String(first + i).padStart(2, "0")}`;
    return { value, label: formatMonthYear(value) };
  });
  // The three before, nearest last, each said to be a month whose salary was paid in this quarter.
  const before = [3, 2, 1].map((back) => {
    let y = year;
    let mo = first - back;
    if (mo <= 0) { mo += 12; y -= 1; }
    const value = `${y}-${String(mo).padStart(2, "0")}`;
    return { value, label: `${formatMonthYear(value)} (salary paid in this quarter)` };
  });
  return [...own, ...before];
}
