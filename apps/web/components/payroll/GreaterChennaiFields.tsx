"use client";

/** Where in Tamil Nadu an employee works, and the income Greater Chennai's professional tax is read against (POST-A-885). Part of the one employee
 *  form (AddEmployeeModal); what it sends is lib/payroll/greaterChennai.ts. */
import { financialYearChoicesAround } from "@/lib/dates/periods";
import type { ChennaiForm, LocalBody } from "@/lib/payroll/greaterChennai";

const BOX = "w-full border rounded-lg px-3 py-2 text-sm";

export function GreaterChennaiFields({ value, onChange }: { value: ChennaiForm; onChange: (next: ChennaiForm) => void }) {
  return (
    <>
      <div className="col-span-2 max-sm:col-span-1">
        <label htmlFor="pt-local-body" className="block text-xs font-medium text-ps-body mb-1">Where in Tamil Nadu they work</label>
        <select id="pt-local-body" className={BOX} value={value.body} onChange={e => onChange({ ...value, body: e.target.value as LocalBody })}>
          <option value="">Not recorded</option>
          <option value="greater_chennai">Inside the Greater Chennai Corporation&apos;s limits</option>
          <option value="elsewhere">Somewhere else in Tamil Nadu</option>
        </select>
        <span className="block text-3xs text-ps-hint mt-1 leading-tight">
          Each city or town there charges its own professional tax. Greater Chennai&apos;s is taken from the pay of August and January. For anywhere
          else nothing is deducted, and the payroll run says so.
        </span>
      </div>
      {value.body === "greater_chennai" && (
        <>
          <div>
            <label htmlFor="pt-half-yearly-income" className="block text-xs font-medium text-ps-body mb-1">Average half-yearly income (Rs)</label>
            <input id="pt-half-yearly-income" inputMode="decimal" className={BOX} value={value.income}
              onChange={e => onChange({ ...value, income: e.target.value })} />
          </div>
          <div>
            <label htmlFor="pt-half-yearly-income-year" className="block text-xs font-medium text-ps-body mb-1">Financial year of that income</label>
            <select id="pt-half-yearly-income-year" className={BOX} value={value.year} onChange={e => onChange({ ...value, year: e.target.value })}>
              {financialYearChoicesAround().map(y => <option key={y} value={y}>{y}</option>)}
            </select>
          </div>
          <p className="col-span-2 max-sm:col-span-1 text-3xs text-ps-hint leading-tight">
            The tax goes by last year&apos;s pay, without any bonus or gratuity, divided by two. Leave it blank where last year&apos;s payslips are all here:
            they are used. A payroll run asks for it when they are not.
          </p>
        </>
      )}
    </>
  );
}
