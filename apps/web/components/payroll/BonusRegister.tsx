"use client";

/**
 * The annual statutory bonus register — the Code on Wages 2019, section 26 (the Payment of Bonus Act 1965 before 21-11-2025) (PAY-23).
 *
 * DECIDES NOTHING. Who is owed a bonus, on what wages, at what rate, under which of the two laws and when it is due are
 * `apps/api/domain/payroll/bonus.py` and `bonus_register.py`, served by GET /api/payroll/bonus-register. Every sentence on this
 * screen — the reasons, the gaps, the notes, the question about the year with two laws — is the server's.
 *
 * What the CA records here is the part no ledger holds: the employer's rate from their allocable surplus, the minimum wage, which law is
 * followed for the year the Code commenced inside (POST-A-666), and a dismissal that forfeits the bonus.
 *
 * NOTHING IS POSTED FROM HERE, and that is the server's decision rather than an omission: the provision is a journal the CA raises,
 * because the rate is their determination and the account is their choice.
 */
import { useCallback, useEffect, useState } from "react";
import { RefreshCw, Scale } from "lucide-react";
import { Field, Input, Select } from "@/components/ui/field";
import { api } from "@/lib/api";
import type { BonusRegister as BonusRegisterData } from "@/lib/api";
import { paiseFromRupeeInput, bpsFromPercentInput } from "@/lib/money/rupeeInput";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { Callout, GapList } from "@/components/ui/callout";
import { objectWithLists } from "@/lib/api/shape";
import { formatDate } from "@/lib/services/formatting";
import { Button } from "@/components/ui/button";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { usePermissions } from "@/lib/auth/AuthContext";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { istToday, toLocalISO } from "@/lib/dateMath";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import type { Answer } from "@/lib/api/contract";

/** A figure, or the dash of one that waits for an answer. */
function rupees(paise: number | null): string {
  if (paise == null) return "—";
  return "₹" + (paise / 100).toLocaleString("en-IN", {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  });
}

type Law = Answer<"PUT /api/payroll/bonus-declaration", "governing_law">;

export function BonusRegisterTab({ clientId }: { clientId: string }) {
  const years = financialYearChoicesAround();
  const [year, setYear] = useState(years[0] ?? "");
  const [data, setData] = useState<BonusRegisterData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  // Recording the declaration is a write its route asks payroll write for; inside Reports (ReadOnlyView) it is not offered.
  const mayRecord = usePermissions().can("payroll", "write");
  // Initialised from the SERVER on load and empty until the employer's rate is recorded: the register asks for it (POST-A-998).
  const [rate, setRate] = useState("");
  const [minWage, setMinWage] = useState("");
  const [employment, setEmployment] = useState("");
  const [surplus, setSurplus] = useState("");
  const [law, setLaw] = useState<Law | "">("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    if (!clientId || !year) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.payroll.bonusRegister({
        client_id: clientId, accounting_year: year,
      });
      if (!res.success) {
        setError(res.error || "Couldn't load the bonus register.");
        setData(null);
        return;
      }
      setData(objectWithLists<BonusRegisterData>(res.data, "employees", "notes", "laws", "disqualified") ?? null);
      const d = res.data?.declaration;
      setRate(res.data?.rate_bps != null ? (res.data.rate_bps / 100).toFixed(2) : "");
      setMinWage(d?.minimum_wage_monthly_paise != null
        ? (d.minimum_wage_monthly_paise / 100).toString() : "");
      setEmployment(d?.scheduled_employment ?? "");
      setLaw((res.data?.governing_law ?? "") as Law | "");
      setSurplus(d?.allocable_surplus_paise != null
        ? (d.allocable_surplus_paise / 100).toString() : "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't load the bonus register.");
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [clientId, year]);

  useEffect(() => { void load(); }, [load]);

  async function saveDeclaration() {
    // A BLANK box is null — "not recorded" — and never 0. paiseFromRupeeInput
    // reads blank as 0 because that is right for a line amount, and here it was
    // wrong three times: a blank §12 minimum wage was stored as ₹0, which the
    // engine reads as a figure somebody recorded, so the register printed
    // "minimum wage ₹0.00 a month" and the gap naming the fallback it had used
    // never appeared; a blank surplus claimed a surplus of nil; and a cleared
    // rate asked for 0%. Text that is not an amount is refused, not sent: the
    // parser's null would otherwise read as blank and be silently dropped.
    const blank = (s: string) => s.trim() === "";
    const rateBps = blank(rate) ? null : bpsFromPercentInput(rate);
    const surplusPaise = blank(surplus) ? null : paiseFromRupeeInput(surplus);
    const minWagePaise = blank(minWage) ? null : paiseFromRupeeInput(minWage);
    const unreadable = [
      !blank(rate) && rateBps === null ? `rate "${rate}"` : null,
      !blank(surplus) && surplusPaise === null ? `allocable surplus "${surplus}"` : null,
      !blank(minWage) && minWagePaise === null ? `minimum wage "${minWage}"` : null,
    ].filter((m): m is string => m !== null);
    if (unreadable.length > 0) {
      setError(`Not saved — ${unreadable.join(", ")} is not a plain number `
        + "(digits and up to two decimals; an amount may be grouped like 1,25,000, the rate takes no comma). Leave a box blank "
        + "for not recorded.");
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const res = await api.payroll.saveBonusDeclaration({
        client_id: clientId,
        accounting_year: year,
        // What was typed, or nothing. The server asks for the rate where it is blank and confines it to the §10-§11 band.
        rate_bps: rateBps,
        allocable_surplus_paise: surplusPaise,
        minimum_wage_monthly_paise: minWagePaise,
        scheduled_employment: employment || null,
        governing_law: law || null,
      });
      if (!res.success) {
        setError(res.error || "Couldn't record the determination.");
        return;
      }
      setEditing(false);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't record the determination.");
    } finally {
      setSaving(false);
    }
  }

  const lawName = (value: string | null) => (data?.laws ?? []).find((l) => l.value === value)?.label ?? "";

  const list = useList(data?.employees ?? [], {
    employee: (e) => e.employee_name,
    wage: (e) => e.monthly_salary_paise,
    months: (e) => e.months_worked,
    days: (e) => e.working_days,
    counted: (e) => (e.eligible ? e.wages_counted_paise : null),
    payable: (e) => (e.eligible ? e.payable_paise ?? e.minimum_paise : null),
  });
  return (
    <div className="p-5 space-y-4">
      <div className="flex items-end justify-between gap-4 max-sm:flex-col max-sm:items-start">
        <div>
          <div className="flex items-center gap-2">
            <Scale size={14} className="text-brand" />
            <h2 className="text-sm font-semibold text-ps-ink">
              Statutory bonus
            </h2>
          </div>
          <p className="text-2xs text-ps-label mt-0.5">
            Code on Wages 2019, section 26 (the Payment of Bonus Act 1965 before
            21-11-2025) · the minimum is payable whether or not there is an
            allocable surplus
          </p>
        </div>
        <div className="flex items-end gap-2">
          <Field label="Accounting year" htmlFor="bonus-year" size="sm">
            <Select value={year} onChange={(e) => setYear(e.target.value)} size="sm" className="w-auto">
              {years.map((y) => <option key={y} value={y}>{y}</option>)}
            </Select>
          </Field>
          <button aria-label="Load the bonus register again" onClick={load}
                  className="p-1.5 mb-0.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label">
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          </button>
        </div>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {loading && !data && (
        <LoadingRegion label="Loading the bonus register">
          <SkeletonText lines={3} />
        </LoadingRegion>
      )}

      {data && (
        <>
          {/* The employer's own determination. */}
          <div className="border border-ps-border rounded-lg bg-white">
            <div className="px-4 py-3 flex items-start justify-between gap-4">
              <div className="min-w-0 space-y-1">
                <p className="text-xs font-semibold text-ps-ink">
                  {data.rate_bps == null ? "Rate not recorded" : `Rate ${(data.rate_bps / 100).toFixed(2)}%`}
                  {data.rate_is_the_statutory_minimum && (
                    <span className="ml-2 px-1.5 py-0.5 rounded text-3xs bg-ps-muted text-ps-label border border-ps-border">
                      statutory minimum
                    </span>
                  )}
                </p>
                {data.rate_question && <p className="text-2xs text-ps-body leading-relaxed">{data.rate_question}</p>}
                <p className="text-2xs text-ps-label">
                  Due {formatDate(data.due_date)}
                  {data.minimum_wage_monthly_paise != null && (
                    <> · minimum wage {rupees(data.minimum_wage_monthly_paise)} a month
                      {data.scheduled_employment ? ` (${data.scheduled_employment})` : ""}</>
                  )}
                </p>
                {data.laws.length > 1 && (
                  <p className="text-2xs text-ps-label">
                    {data.governing_law ? `Law followed: ${lawName(data.governing_law)}` : "Law followed: not recorded"}
                  </p>
                )}
              </div>
              {mayRecord && (
              <button onClick={() => setEditing((v) => !v)}
                      className="shrink-0 px-2.5 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
                {editing ? "Cancel" : "Record"}
              </button>
              )}
            </div>

            {editing && mayRecord && (
              <div className="border-t border-ps-border px-4 py-3 grid grid-cols-1 sm:grid-cols-2 gap-3">
                <Field label="Rate of bonus, %" htmlFor="bonus-rate" size="sm">
                  <Input value={rate} onChange={(e) => setRate(e.target.value)} size="sm" />
                </Field>
                <Field label="Allocable surplus ₹ (optional)" htmlFor="bonus-surplus" size="sm">
                  <Input value={surplus} onChange={(e) => setSurplus(e.target.value)} size="sm" />
                </Field>
                <Field label="Minimum wage, ₹ a month" htmlFor="bonus-minwage" size="sm">
                  <Input value={minWage} onChange={(e) => setMinWage(e.target.value)} size="sm" />
                </Field>
                <Field label="Scheduled employment" htmlFor="bonus-employment" size="sm">
                  <Input value={employment} onChange={(e) => setEmployment(e.target.value)} size="sm" />
                </Field>
                {data.laws.length > 1 && (
                  <div className="sm:col-span-2">
                    <Field label="Law followed for this year" htmlFor="bonus-law" size="sm" hint={data.law_question ?? undefined}>
                      <Select value={law} onChange={(e) => setLaw(e.target.value as Law | "")} size="sm">
                        <option value="">Not recorded</option>
                        {data.laws.map((l) => <option key={l.value} value={l.value}>{l.label}</option>)}
                      </Select>
                    </Field>
                  </div>
                )}
                <div className="sm:col-span-2 flex justify-end">
                  <Button variant="plain" size="none" onClick={saveDeclaration} disabled={saving}
                          className="px-2.5 py-1.5 text-xs bg-brand-dark text-white rounded-lg hover:bg-brand disabled:opacity-50">
                    {saving ? "Saving…" : "Record"}
                  </Button>
                </div>
              </div>
            )}
          </div>

          {/* Totals. */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[
              ["Payable", rupees(data.total_payable_paise)],
              ["Minimum", rupees(data.total_minimum_paise)],
              ["Maximum", rupees(data.total_maximum_paise)],
              ["Employees", `${data.eligible_count} in · ${data.excluded_count} out${data.waiting_count > 0 ? ` · ${data.waiting_count} waiting` : ""}`],
            ].map(([label, value]) => (
              <div key={label} className="border border-ps-border rounded-lg bg-white px-3 py-2">
                <p className="text-3xs text-ps-hint">{label}</p>
                <p className="text-sm font-semibold text-ps-ink tabular-nums">{value}</p>
              </div>
            ))}
          </div>

          <GapList gaps={data.gaps} tone="attention" />

          <ListSearch list={list} label="Search the employees on the bonus register" of={clientId} className="px-0 pt-0" />
          <div className="border border-ps-border rounded-lg bg-white overflow-x-auto">
            <table className="w-full text-2xs">
              <thead className="bg-ps-bg text-ps-label">
                <tr>
                  <SortTh list={list} by="employee" className="text-left px-3 py-2 font-medium">Employee</SortTh>
                  <SortTh list={list} by="wage" className="text-right px-3 py-2 font-medium">Monthly wage</SortTh>
                  <SortTh list={list} by="months" className="text-right px-3 py-2 font-medium">Months</SortTh>
                  <SortTh list={list} by="days" className="text-right px-3 py-2 font-medium">Days worked</SortTh>
                  <SortTh list={list} by="counted" className="text-right px-3 py-2 font-medium">Wages counted</SortTh>
                  <SortTh list={list} by="payable" className="text-right px-3 py-2 font-medium">Payable</SortTh>
                </tr>
              </thead>
              <tbody>
                {list.rows.map((e) => (
                  <tr key={e.employee_id} className="border-t border-ps-border align-top">
                    <td className="px-3 py-2">
                      <p className="text-ps-ink">{e.employee_name}</p>
                      {(e.questions ?? []).map((q) => (
                        <p key={q} className="text-3xs text-ps-body mt-0.5 leading-relaxed">{q}</p>
                      ))}
                      {[...e.reasons, ...e.gaps].map((r, i) => (
                        <p key={i} className="text-3xs text-ps-hint mt-0.5 leading-relaxed">{r}</p>
                      ))}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{rupees(e.monthly_salary_paise)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{e.months_worked}</td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      {e.working_days == null ? "—" : e.working_days}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      {e.eligible ? rupees(e.wages_counted_paise) : "—"}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums font-medium">
                      {!e.eligible ? "—" : e.payable_paise == null && e.minimum_paise != null && e.maximum_paise != null
                        ? `${rupees(e.minimum_paise)} to ${rupees(e.maximum_paise)}` : rupees(e.payable_paise)}
                      {e.other_law && e.other_payable_paise != null && e.other_payable_paise !== e.payable_paise && (
                        <span className="block text-3xs font-normal text-ps-label">
                          {rupees(e.other_payable_paise)} under {lawName(e.other_law)}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
                {data.employees.length === 0 && (
                  <tr><td colSpan={6} className="px-3 py-6 text-center text-ps-hint"><div>
                    No employees on this client&apos;s payroll master.
                  </div></td></tr>
                )}

                <NoMatchRow list={list} span={6} />
              </tbody>
            </table>
          </div>

          {mayRecord && data.employees.length > 0 && (
            <DisqualificationForm clientId={clientId} year={year} data={data} onChanged={load} />
          )}

          <div className="space-y-1">
            {data.notes.map((n, i) => (
              <p key={i} className="text-2xs text-ps-label leading-relaxed">{n}</p>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

/** A dismissal on a ground the law names, which forfeits the employee's whole bonus for the year. The grounds are the server's list, and it
 *  refuses one the year's law does not have. */
function DisqualificationForm({ clientId, year, data, onChanged }: {
  clientId: string; year: string; data: BonusRegisterData; onChanged: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [employee, setEmployee] = useState("");
  const [ground, setGround] = useState("");
  const [dismissedOn, setDismissedOn] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();
  const nameOf = (id: string) => data.employees.find((e) => e.employee_id === id)?.employee_name ?? "This employee";

  const send = async (call: () => Promise<{ success: boolean; error?: string | null }>, failed: string) => {
    setSaving(true); setError(null);
    try {
      const res = await call();
      if (!res.success) { setError(res.error || failed); return false; }
      await onChanged();
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : failed);
      return false;
    } finally {
      setSaving(false);
    }
  };

  async function record() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!employee || !ground || !dismissedOn) { setError("Choose the employee and the ground, and enter the date of dismissal."); return; }
    const done = await send(() => api.payroll.saveBonusDisqualification({
      client_id: clientId, employee_id: employee, accounting_year: year, ground, dismissed_on: dismissedOn,
    }), "Couldn't record the dismissal.");
    if (done) { setEmployee(""); setGround(""); setDismissedOn(""); setOpen(false); }
  }

  async function remove(id: string) {
    if (!(await confirmDialog({ message: `Remove the dismissal recorded for ${nameOf(id)}? Their bonus for ${year} is then worked out again.` }))) return;
    await send(() => api.payroll.removeBonusDisqualification({ client_id: clientId, employee_id: id, accounting_year: year }),
      "Couldn't remove the dismissal.");
  }

  return (
    <div className="border border-ps-border rounded-lg bg-white">
      <div className="px-4 py-3 flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-xs font-semibold text-ps-ink">Dismissals that forfeit the bonus</p>
          {data.disqualified.length === 0 && <p className="text-2xs text-ps-label mt-0.5">None recorded for {year}.</p>}
          {data.disqualified.map((d) => (
            <p key={d.employee_id} className="text-2xs text-ps-body mt-0.5">
              {nameOf(d.employee_id)}: {data.section_9_grounds.find((g) => g.value === d.ground)?.label ?? d.ground}{" "}
              <Button variant="plain" size="none" onClick={() => remove(d.employee_id)} disabled={saving}
                      className="text-2xs text-state-problem hover:underline disabled:opacity-50">Remove</Button>
            </p>
          ))}
        </div>
        <button onClick={() => { setOpen((v) => !v); setError(null); }}
                className="shrink-0 px-2.5 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
          {open ? "Cancel" : "Add a dismissal"}
        </button>
      </div>
      {error && <div className="px-4 pb-3"><Callout tone="problem">{error}</Callout></div>}
      {open && (
        <div className="border-t border-ps-border px-4 py-3 grid grid-cols-1 sm:grid-cols-3 gap-3">
          <Field label="Employee" htmlFor="bonus-dismissed" size="sm">
            <Select value={employee} onChange={(e) => setEmployee(e.target.value)} size="sm">
              <option value="">Choose</option>
              {data.employees.map((e) => <option key={e.employee_id} value={e.employee_id}>{e.employee_name}</option>)}
            </Select>
          </Field>
          <Field label="Dismissed for" htmlFor="bonus-ground" size="sm">
            <Select value={ground} onChange={(e) => setGround(e.target.value)} size="sm">
              <option value="">Choose</option>
              {data.section_9_grounds.map((g) => <option key={g.value} value={g.value}>{g.label}</option>)}
            </Select>
          </Field>
          <Field label="Date of dismissal" htmlFor="bonus-dismissed-on" size="sm">
            <DateInput id="bonus-dismissed-on" size="sm"
                       value={dismissedOn} onChange={setDismissedOn} max={toLocalISO(istToday())}
                       onStateChange={dates.watch("dismissed", "Date of dismissal", { afterMax: true })} />
          </Field>
          <div className="sm:col-span-3 flex justify-end">
            <Button variant="plain" size="none" onClick={record} disabled={saving}
                    className="px-2.5 py-1.5 text-xs bg-brand-dark text-white rounded-lg hover:bg-brand disabled:opacity-50">
              {saving ? "Saving…" : "Record dismissal"}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
