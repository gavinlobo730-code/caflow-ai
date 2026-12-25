"use client";

/**
 * Salary from another employer in the same year (POST-A-084): what an employee furnished of the salary another employer paid them
 * this financial year and the tax that employer deducted, so this employer's monthly tax takes both into account.
 *
 * DECIDES NOTHING. Which form the year uses, which figure to enter, what the record does and what it does not are the server's
 * sentences, shown as sent. A box is never pre-filled and a blank amount is "not entered", which the form refuses rather than
 * reading as nil. Saving posts nothing, makes no payslip and remits nothing.
 */
import { useCallback, useEffect, useState } from "react";
import { Loader2, Briefcase } from "lucide-react";
import { Field, Input, Select } from "@/components/ui/field";
import { DateInput } from "@/components/ui/date-input";
import { api } from "@/lib/api";
import type { OtherEmployerSalaryList } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaise as rupees } from "@/lib/money/format";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { objectWithLists } from "@/lib/api/shape";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { LoadingRegion } from "@/components/ui/skeleton";

const AMOUNTS = [
  ["salary", "Salary reported by the other employer"],
  ["tds", "Tax that employer deducted"],
  ["pt", "Professional tax that employer deducted"],
] as const;
type AmountKey = (typeof AMOUNTS)[number][0];
const BLANK: Record<AmountKey, string> = { salary: "", tds: "", pt: "" };
/** Said when any of the three date boxes is empty: the server needs all three, and a blank one is not sent for it to refuse. */
const DATES_NEEDED = "Not saved: enter all three dates (furnished on, employed there from, employed there to).";

export function OtherEmployerSalaryPanel({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const years = financialYearChoicesAround();
  const [year, setYear] = useState(years[0] ?? "");
  const [data, setData] = useState<OtherEmployerSalaryList | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** `"new"` while a record is being added, the record's id while one is being changed, null when the form is closed. */
  const [editing, setEditing] = useState<string | null>(null);
  const [employeeId, setEmployeeId] = useState("");
  const [employer, setEmployer] = useState("");
  const [tan, setTan] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [furnished, setFurnished] = useState("");
  const [amounts, setAmounts] = useState<Record<AmountKey, string>>(BLANK);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const dates = useDateProblems();

  const load = useCallback(async () => {
    if (!clientId || !year) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.payroll.otherEmployerSalary(clientId, year);
      if (!res.success || !res.data) { setError(res.error || "Couldn't read the records of salary from another employer."); setData(null); return; }
      setData(objectWithLists<OtherEmployerSalaryList>(res.data, "rows", "employees"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't read the records of salary from another employer.");
    } finally {
      setLoading(false);
    }
  }, [clientId, year]);
  useEffect(() => { void load(); }, [load]);

  function open(recordId: string | null) {
    const row = recordId ? (data?.rows ?? []).find((r) => r.id === recordId) : undefined;
    const rs = (p: number | undefined) => (p === undefined ? "" : (p / 100).toFixed(2));
    setEditing(recordId ?? "new");
    setError(null);
    setEmployeeId(row?.employee_id ?? "");
    setEmployer(row?.employer_name ?? "");
    setTan(row?.employer_tan ?? "");
    setFrom(row?.period_from ?? "");
    setTo(row?.period_to ?? "");
    setFurnished(row?.furnished_on ?? "");
    setAmounts({ salary: rs(row?.salary_paise), tds: rs(row?.tds_paise), pt: rs(row?.professional_tax_paise) });
    setNote(row?.source_note ?? "");
  }

  async function save() {
    if (!editing || saving) return;
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!furnished || !from || !to) { setError(DATES_NEEDED); return; }
    if (!employeeId) { setError("Not saved: choose the employee."); return; }
    const paise: Partial<Record<AmountKey, number>> = {};
    for (const [k, label] of AMOUNTS) {
      // A blank box is not entered, and is refused: the shared parser reads blank as 0, which here would be a claim.
      if (amounts[k].trim() === "") { setError(`Not saved: ${label} is blank. Enter 0 if it was nil.`); return; }
      const v = paiseFromRupeeInput(amounts[k]);
      if (v === null) { setError(`Not saved: ${label} "${amounts[k]}" is not an amount (digits and up to two decimals).`); return; }
      paise[k] = v;
    }
    setSaving(true);
    setError(null);
    try {
      const body = {
        client_id: clientId, employee_id: employeeId, financial_year: year,
        employer_name: employer.trim(), employer_tan: tan.trim() || null,
        period_from: from, period_to: to, furnished_on: furnished,
        salary_paise: paise.salary!, tds_paise: paise.tds!, professional_tax_paise: paise.pt!,
        source_note: note.trim() || null,
      };
      const res = editing === "new"
        ? await api.payroll.recordOtherEmployerSalary(body)
        : await api.payroll.changeOtherEmployerSalary(editing, body);
      if (!res.success) { setError(res.error || "Couldn't save the record."); return; }
      setEditing(null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save the record.");
    } finally {
      setSaving(false);
    }
  }

  async function remove(recordId: string) {
    if (saving) return;
    setSaving(true);
    setError(null);
    try {
      const res = await api.payroll.deleteOtherEmployerSalary(clientId, recordId);
      if (!res.success) { setError(res.error || "Couldn't take the record back."); return; }
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't take the record back.");
    } finally {
      setSaving(false);
    }
  }

  const rows = data?.rows ?? [];
  const employees = data?.employees ?? [];

  return (
    <div className="p-5 space-y-4 border-t border-ps-border">
      <div className="flex items-end justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Briefcase size={14} className="text-brand" />
            <h2 className="text-sm font-semibold text-ps-ink">Other employers</h2>
          </div>
          <p className="text-2xs text-ps-label mt-0.5">
            Salary another employer paid an employee this year and the tax it deducted, for an employee who joined part-way
            through the year or works for another employer as well{data ? ` (${data.form})` : ""}
          </p>
        </div>
        <div className="flex items-end gap-2">
          {mayWrite && data && employees.length > 0 && (
            <Button size="sm" variant="outline" onClick={() => open(null)}>Record</Button>
          )}
          <Field label="Financial year" htmlFor="other-employer-year" size="sm">
            <Select value={year} onChange={(e) => { setYear(e.target.value); setEditing(null); }} size="sm" className="w-auto">
              {years.map((y) => <option key={y} value={y}>{y}</option>)}
            </Select>
          </Field>
        </div>
      </div>

      {data && (
        <Callout tone="note" title="What this is, and is not">
          <p>{data.which_figure}</p>
          <p className="mt-1">{data.carries}</p>
          <p className="mt-1">{data.does_not_carry}</p>
          {data.open_reading && <p className="mt-1">{data.open_reading}</p>}
        </Callout>
      )}
      {error && <Callout tone="problem">{error}</Callout>}

      {loading && !data && <LoadingRegion label="Reading the records of salary from another employer"><span /></LoadingRegion>}
      {data && rows.length === 0 && (
        <p className="text-xs text-ps-label">
          No salary from another employer is recorded for {year}. That is right for an employee who had none, and for one who has
          not furnished it.
        </p>
      )}
      {data && rows.length > 0 && (
        <div className="ps-table-scroll">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-ps-label bg-ps-bg">
                <th className="py-1.5">Employee</th><th>Other employer</th><th>Period</th><th>Furnished on</th>
                <th className="text-right">Salary</th><th className="text-right">Tax deducted</th>
                <th className="text-right">Professional tax</th><th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-t">
                  <td className="py-1.5">{r.employee_name ?? r.employee_id}</td>
                  <td>{r.employer_name}{r.employer_tan ? ` · ${r.employer_tan}` : ""}</td>
                  <td>{formatDate(r.period_from)} to {formatDate(r.period_to)}</td>
                  <td>{formatDate(r.furnished_on)}</td>
                  <td className="text-right">{rupees(r.salary_paise)}</td>
                  <td className="text-right">{rupees(r.tds_paise)}</td>
                  <td className="text-right">{rupees(r.professional_tax_paise)}</td>
                  <td className="text-right whitespace-nowrap">
                    {mayWrite && (<>
                      <Button size="sm" variant="ghost" onClick={() => open(r.id)}>Edit</Button>
                      <Button size="sm" variant="ghost" disabled={saving} onClick={() => remove(r.id)}>Take back</Button>
                    </>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editing && mayWrite && data && (
        <div className="rounded-lg border p-4 space-y-3">
          <h3 className="text-xs font-semibold">{editing === "new" ? "Record" : "Change"} salary from another employer · {year}</h3>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 max-sm:grid-cols-1">
            <Field label="Employee" htmlFor="oe-employee" size="sm">
              <Select value={employeeId} onChange={(e) => setEmployeeId(e.target.value)} size="sm" disabled={editing !== "new"}>
                <option value="">Choose</option>
                {employees.map((e) => <option key={e.employee_id} value={e.employee_id}>{e.employee_name ?? e.employee_id}</option>)}
              </Select>
            </Field>
            <Field label="Other employer's name" htmlFor="oe-name" size="sm">
              <Input value={employer} onChange={(e) => setEmployer(e.target.value)} size="sm" />
            </Field>
            <Field label="Its TAN, if known" htmlFor="oe-tan" size="sm">
              <Input value={tan} onChange={(e) => setTan(e.target.value.toUpperCase())} size="sm" />
            </Field>
            <Field label="Furnished by the employee on" htmlFor="oe-furnished" size="sm">
              <DateInput id="oe-furnished" className="w-full border border-ps-border rounded-lg px-2.5 py-1.5 text-xs"
                         value={furnished} onChange={setFurnished} financialYear={year}
                         onStateChange={dates.watch("furnished", "Furnished on")} />
            </Field>
            <Field label="Employed there from" htmlFor="oe-from" size="sm">
              <DateInput id="oe-from" className="w-full border border-ps-border rounded-lg px-2.5 py-1.5 text-xs"
                         value={from} onChange={setFrom} financialYear={year}
                         onStateChange={dates.watch("from", "Employed there from")} />
            </Field>
            <Field label="Employed there to" htmlFor="oe-to" size="sm">
              <DateInput id="oe-to" className="w-full border border-ps-border rounded-lg px-2.5 py-1.5 text-xs"
                         value={to} onChange={setTo} financialYear={year} anchor={from || null} notBefore={from || null}
                         onStateChange={dates.watch("to", "Employed there to")} />
            </Field>
            {AMOUNTS.map(([k, label]) => (
              <Field key={k} label={`${label} (₹)`} htmlFor={`oe-${k}`} size="sm">
                <Input value={amounts[k]} onChange={(e) => setAmounts({ ...amounts, [k]: e.target.value })} inputMode="decimal" size="sm" />
              </Field>
            ))}
            <Field label="Where the figures came from" htmlFor="oe-note" size="sm" className="md:col-span-2">
              <Input value={note} onChange={(e) => setNote(e.target.value)} size="sm" />
            </Field>
          </div>
          <div className="flex gap-2">
            <Button size="sm" disabled={saving} onClick={() => save()}>
              {saving ? <Loader2 size={12} className="animate-spin" /> : null} Save record
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
          </div>
        </div>
      )}
    </div>
  );
}
