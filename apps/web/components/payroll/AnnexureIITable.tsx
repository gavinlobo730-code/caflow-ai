"use client";

/**
 * The year's salary detail (the 24Q Annexure II source), one row per employee. Moved out of PayrollWorkspace on 25-12-2026 with the
 * markup it had, when it gained two columns (POST-A-084): where an employee furnished another employer's salary for the year, the
 * salary and the tax that employer reported are shown in their own columns. "Gross salary" and "TDS" stay this employer's own;
 * the income under the head Salaries is worked on both, which is why the extra columns appear beside it. Every figure is the
 * server's: nothing is added up here.
 */
import type { AnnexureIIResponse, AnnexureIIRow } from "@/lib/api";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

export function AnnexureIITable({ rows, totals, fmt }: {
  rows: AnnexureIIRow[];
  totals: AnnexureIIResponse["totals"];
  /** The workspace's own two-decimal rupee formatter, so the table reads as the rest of the screen does. */
  fmt: (paise: number) => string;
}) {
  // Shown only where some employee has figures from another employer; otherwise the table is the one it always was.
  const otherEmployers = rows.some((r) => (r.other_employer_salary_paise ?? 0) > 0 || (r.other_employer_tds_paise ?? 0) > 0);
  // The same for other income, and for tax others deducted or collected, that the employee reported (POST-A-929).
  const reported = rows.some((r) => (r.reported_other_income_paise ?? 0) > 0 || (r.reported_other_tax_paise ?? 0) > 0);
  const list = useList(rows, {
    employee: (r) => r.name,
    pan: (r) => r.pan,
    regime: (r) => (r.regime === "new" ? "115BAC" : "Old"),
    months: (r) => r.months_paid,
    gross: (r) => r.gross_salary_paise,
    income: (r) => r.income_under_salaries_paise,
    tds: (r) => r.tds_deducted_paise,
  });
  return (
    <div className="overflow-x-auto">
      <ListSearch list={list} label="Search the employees of this year" of="this page's client" className="px-0 pt-0" />
      <table className="w-full text-2xs">
        <thead>
          <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
            <SortTh list={list} by="employee" className="py-1.5 pr-2">Employee</SortTh>
            <SortTh list={list} by="pan" className="py-1.5 pr-2">PAN</SortTh>
            <SortTh list={list} by="regime" className="py-1.5 pr-2">Regime</SortTh>
            <SortTh list={list} by="months" className="py-1.5 pr-2 text-right">Months</SortTh>
            <SortTh list={list} by="gross" className="py-1.5 pr-2 text-right">Gross salary</SortTh>
            {otherEmployers && <th className="py-1.5 pr-2 text-right">Reported by other employer(s)</th>}
            <SortTh list={list} by="income" className="py-1.5 pr-2 text-right">Income u/h Salaries</SortTh>
            <SortTh list={list} by="tds" className={otherEmployers || reported ? "py-1.5 pr-2 text-right" : "py-1.5 text-right"}>TDS</SortTh>
            {otherEmployers && <th className={reported ? "py-1.5 pr-2 text-right" : "py-1.5 text-right"}>TDS by other employer(s)</th>}
            {reported && <th className="py-1.5 pr-2 text-right">Other income reported</th>}
            {reported && <th className="py-1.5 text-right">Other TDS and TCS reported</th>}
          </tr>
        </thead>
        <tbody>
          {list.rows.map((r) => (
            <tr key={r.employee_id} className="border-b border-ps-border">
              <td className="py-1.5 pr-2 text-ps-ink">{r.name}</td>
              <td className="py-1.5 pr-2 font-mono text-3xs">{r.pan || "—"}</td>
              <td className="py-1.5 pr-2">{r.regime === "new" ? "115BAC" : "Old"}</td>
              <td className="py-1.5 pr-2 text-right">{r.months_paid}</td>
              <td className="py-1.5 pr-2 text-right">{fmt(r.gross_salary_paise)}</td>
              {otherEmployers && <td className="py-1.5 pr-2 text-right">{fmt(r.other_employer_salary_paise ?? 0)}</td>}
              <td className="py-1.5 pr-2 text-right">{fmt(r.income_under_salaries_paise)}</td>
              <td className={otherEmployers || reported ? "py-1.5 pr-2 text-right" : "py-1.5 text-right"}>{fmt(r.tds_deducted_paise)}</td>
              {otherEmployers && <td className={reported ? "py-1.5 pr-2 text-right" : "py-1.5 text-right"}>{fmt(r.other_employer_tds_paise ?? 0)}</td>}
              {reported && <td className="py-1.5 pr-2 text-right">{fmt(r.reported_other_income_paise ?? 0)}</td>}
              {reported && <td className="py-1.5 text-right">{fmt(r.reported_other_tax_paise ?? 0)}</td>}
            </tr>
          ))}
          <NoMatchRow list={list} span={12} />
          <tr className="font-semibold text-ps-ink">
            <td className="py-1.5 pr-2" colSpan={4}>
              TOTAL · {totals.employees ?? rows.length} employee(s)
            </td>
            <td className="py-1.5 pr-2 text-right">{fmt(totals.gross_salary_paise ?? 0)}</td>
            {otherEmployers && <td className="py-1.5 pr-2 text-right">{fmt(totals.other_employer_salary_paise ?? 0)}</td>}
            <td className="py-1.5 pr-2 text-right">{fmt(totals.income_under_salaries_paise ?? 0)}</td>
            <td className={otherEmployers || reported ? "py-1.5 pr-2 text-right" : "py-1.5 text-right"}>{fmt(totals.tds_paise ?? 0)}</td>
            {otherEmployers && <td className={reported ? "py-1.5 pr-2 text-right" : "py-1.5 text-right"}>{fmt(totals.other_employer_tds_paise ?? 0)}</td>}
            {reported && <td className="py-1.5 pr-2 text-right">{fmt(totals.reported_other_income_paise ?? 0)}</td>}
            {reported && <td className="py-1.5 text-right">{fmt(totals.reported_other_tax_paise ?? 0)}</td>}
          </tr>

        </tbody>
      </table>
    </div>
  );
}
