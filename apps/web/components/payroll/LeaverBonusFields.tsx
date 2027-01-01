"use client";

/**
 * The statutory bonus of a leaver, inside their settlement. Until it stood here the drawer said bonus was computed and no box asked for it (POST-A-998).
 * Everything left blank is asked by the server where it moves the figure.
 */
import { Input, Select } from "@/components/ui/field";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import type { LeaverBonus } from "@/lib/payroll/leaverBonus";

const LABEL = "text-2xs text-ps-label block";

export function LeaverBonusFields({ value, onChange }: { value: LeaverBonus; onChange: (next: LeaverBonus) => void }) {
  const set = (patch: Partial<LeaverBonus>) => onChange({ ...value, ...patch });
  const box = (label: string, key: "months" | "days" | "rate" | "minimumWage", hint: string) => (
    <label className={LABEL}>{label}
      <Input value={value[key]} inputMode="decimal" onChange={(e) => set({ [key]: e.target.value })} size="sm" className="mt-1" />
      <span className="text-3xs text-ps-hint">{hint}</span>
    </label>
  );
  return (
    <section aria-label="Statutory bonus">
      <h3 className="text-2xs font-semibold text-ps-ink">Statutory bonus</h3>
      <p className="text-3xs text-ps-hint mb-2">
        Code on Wages 2019, section 26 (the Payment of Bonus Act 1965 before 21-11-2025). Worked out on the pay in force now, for the months paid.
      </p>
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Accounting year
          <Select value={value.year} onChange={(e) => set({ year: e.target.value })} size="sm" className="mt-1">
            <option value="">No bonus in this settlement</option>
            {financialYearChoicesAround().map((y) => <option key={y} value={y}>{y}</option>)}
          </Select>
        </label>
        {value.year && (
          <>
            {box("Months paid in that year", "months", "The last months may have no payslip yet, so they are typed.")}
            {box("Days worked in that year", "days", "No bonus is due for fewer than thirty.")}
            {box("Rate of bonus, %", "rate", "8.33 where the employer's surplus is no more than the minimum bonus; up to 20 where it is.")}
            {box("Minimum wage, ₹ a month", "minimumWage", "Needed only for somebody paid more than ₹7,000 a month.")}
          </>
        )}
      </div>
    </section>
  );
}
