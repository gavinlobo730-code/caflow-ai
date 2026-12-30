"use client";

/**
 * One loan's repayment schedule (POST-B-240): the lender's own from its spreadsheet, or worked out by the server from the balance, the rate and the instalment. Each
 * instalment's two parts are what the bank queue then offers on the line that paid it. Nothing is worked out here.
 */
import { useCallback, useEffect, useState } from "react";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportResult, ImportRow } from "@/components/CsvImportModal";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { Button } from "@/components/ui/button";
import { Callout, GapList } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { TableSkeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { SCHEDULE_COLUMNS, scheduleRowProblems, scheduleRows, type LedgerChoice, type LoanScheduleRead } from "@/lib/loans/schedule";
import { formatPaise } from "@/lib/money/format";
import { bpsFromPercentInput, paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import type { Body } from "@/lib/api/contract";

export interface LoanForSchedule { id: string; lender_name: string; outstanding_paise: number; interest_rate_percent: number | string; emi_paise: number | null }

const LENDER = { "": null, bank: true, other: false } as const;
type LenderKind = keyof typeof LENDER;

export function LoanScheduleDialog({ loan, mayWrite, onClose, onChanged }: { loan: LoanForSchedule; mayWrite: boolean; onClose: () => void; onChanged: () => void }) {
  const [read, setRead] = useState<LoanScheduleRead | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string[]>([]);
  const [loanLedger, setLoanLedger] = useState("");
  const [interestLedger, setInterestLedger] = useState("");
  const [lender, setLender] = useState<LenderKind>("");
  const [form, setForm] = useState({ balance: rupeeInputFromPaise(loan.outstanding_paise), rate: String(loan.interest_rate_percent), first: "", instalment: loan.emi_paise ? rupeeInputFromPaise(loan.emi_paise) : "", months: "" });
  const [editing, setEditing] = useState(false);
  const [uploading, setUploading] = useState(false);
  const dates = useDateProblems();
  const { flight, pending } = useSingleFlight();

  const take = useCallback((data: unknown): boolean => {
    const got = objectWithLists<LoanScheduleRead>(data, "instalments", "said");
    if (!got) return false;
    setRead((was) => ({ ...got, ledgers: got.ledgers ?? was?.ledgers }));
    setSaid(got.said);
    if (got.schedule) {
      setLoanLedger(got.schedule.principal_account_id);
      setInterestLedger(got.schedule.interest_account_id);
      setLender(got.schedule.lender_is_a_bank === null ? "" : got.schedule.lender_is_a_bank ? "bank" : "other");
    }
    return true;
  }, []);

  const load = useCallback(async () => {
    setProblem(null);
    try {
      const res = await api.loansAndDeposits.schedule(loan.id);
      if (!res.success || !take(res.data)) throw new Error(res.error ?? "The schedule could not be read.");
    } catch (e) {
      setProblem(failureSentence(e, "The schedule could not be read.", "read"));
    }
  }, [loan.id, take]);
  useEffect(() => { void load(); }, [load]);

  const chosen = () => {
    if (!loanLedger || !interestLedger) throw new Error("Choose the loan's ledger and the ledger its interest goes to.");
    return { principal_account_id: loanLedger, interest_account_id: interestLedger, lender_is_a_bank: LENDER[lender] };
  };

  async function keep(body: Body<"PUT /api/accounting/loans/{loan_id}/schedule">): Promise<LoanScheduleRead> {
    const res = await api.loansAndDeposits.keepSchedule(loan.id, body);
    if (!res.success || !take(res.data)) throw new Error(res.error ?? "The schedule was not kept.");
    setEditing(false);
    onChanged();
    return res.data as LoanScheduleRead;
  }

  async function workItOut() {
    setProblem(null);
    if (dates.first) { dates.refuseWith(setProblem); return; }
    const balance = paiseFromRupeeInput(form.balance);
    const rate = bpsFromPercentInput(form.rate);
    const instalment = form.instalment.trim() ? paiseFromRupeeInput(form.instalment) : null;
    if (balance === null || balance <= 0) { setProblem("Enter what is still owed, as an amount in rupees."); return; }
    if (rate === null) { setProblem("Enter the interest rate for a year, for example 10.5."); return; }
    if (!form.first) { setProblem("Enter the day the next instalment is due."); return; }
    if (form.instalment.trim() && instalment === null) { setProblem("The instalment must be an amount in rupees, or left blank."); return; }
    if (form.months.trim() && !/^[1-9]\d{0,2}$/.test(form.months.trim())) { setProblem("The instalments left must be a whole number, or left blank."); return; }
    try {
      await keep({ ...chosen(), source: "worked_out", balance_paise: balance, annual_rate_bps: rate, first_due_on: form.first, instalment_paise: instalment,
        months: form.months.trim() ? Number(form.months.trim()) : null });
    } catch (e) {
      setProblem(failureSentence(e, "The schedule was not kept."));
    }
  }

  async function importRows(rows: ImportRow[]): Promise<ImportResult> {
    const got = await keep({ ...chosen(), source: "lenders_own", rows: scheduleRows(rows) });
    return { imported: got.instalments.length, errors: [], notes: got.said };
  }

  async function remove() {
    if (!(await confirmDialog({ title: "Remove this schedule?", message: "The bank queue stops offering its instalments. The books are not changed.", confirmLabel: "Remove" }))) return;
    try {
      const res = await api.loansAndDeposits.removeSchedule(loan.id);
      if (!res.success) throw new Error(res.error ?? "The schedule was not removed.");
      onChanged();
      await load();
    } catch (e) {
      setProblem(failureSentence(e, "The schedule was not removed."));
    }
  }

  const held = read?.schedule ?? null;
  const asking = mayWrite && read !== null && (held === null || editing);
  const ledgers = { loan: arrayOrEmpty<LedgerChoice>(read?.ledgers?.loan), interest: arrayOrEmpty<LedgerChoice>(read?.ledgers?.interest) };

  return (
    <Modal title={`Repayment schedule: ${loan.lender_name}`} maxWidthClass="max-w-3xl" onClose={() => { if (!pending) onClose(); }}
      note="Each instalment is offered on the bank line that paid it, already split into what repays the loan and what is interest. You pass the line; nothing is posted by itself.">
      <div className="space-y-4">
        {problem && <Callout tone="problem">{problem}</Callout>}
        {read === null && !problem && <TableSkeleton cols={5} bare />}

        {held && !editing && (
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="text-xs text-ps-body space-y-0.5">
              <p className="font-semibold text-ps-ink">{held.source_words}{held.made_on && <span className="font-normal text-ps-label">, kept {formatDate(held.made_on)}</span>}</p>
              <p>{held.principal_account_name} for the loan, {held.interest_account_name} for the interest</p>
              {held.note && <p className="text-ps-label max-w-xl">{held.note}</p>}
            </div>
            {mayWrite && (
              <div className="flex gap-2">
                <Button size="sm" variant="outline" onClick={() => setEditing(true)}>Change</Button>
                <Button size="sm" variant="outline" flight={flight} onClick={() => remove()}>Remove</Button>
              </div>
            )}
          </div>
        )}
        <GapList gaps={said} tone="attention" title="Different from what is in the books" bulleted />
        {read !== null && held === null && !mayWrite && <EmptyState title="No repayment schedule yet" description="Somebody who can record in the books can upload the lender's own, or have one worked out." />}

        {asking && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              <Field label="Ledger the loan is on" required>
                <AccountLookup accounts={ledgers.loan} value={loanLedger} onChange={setLoanLedger} ariaLabel="Ledger the loan is on" placeholder="Choose a ledger…" />
              </Field>
              <Field label="Ledger its interest goes to" required>
                <AccountLookup accounts={ledgers.interest} value={interestLedger} onChange={setInterestLedger} ariaLabel="Ledger its interest goes to" placeholder="Choose a ledger…" />
              </Field>
              <Field label="Is the lender a bank?" hint="Interest paid to a lender that is not a bank may need tax deducted. A paid line then asks you.">
                <Select value={lender} onChange={(e) => setLender(e.target.value as LenderKind)}>
                  <option value="">Not said</option>
                  <option value="bank">Yes, a bank</option>
                  <option value="other">No</option>
                </Select>
              </Field>
            </div>

            <div className="rounded-lg border border-ps-border p-4 space-y-2">
              <p className="text-sm font-semibold text-ps-ink">The lender&apos;s own schedule</p>
              <p className="text-xs text-ps-label">Best where you have it. Copy the lender&apos;s columns under the template&apos;s headings and upload it.</p>
              <Button size="sm" disabled={!loanLedger || !interestLedger} onClick={() => setUploading(true)}>Upload the schedule…</Button>
              {(!loanLedger || !interestLedger) && <p className="text-3xs text-ps-hint">Choose the two ledgers first.</p>}
            </div>

            {held?.source !== "lenders_own" && (
              <div className="rounded-lg border border-ps-border p-4 space-y-3">
                <p className="text-sm font-semibold text-ps-ink">Or work it out</p>
                <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
                  <Field label="Still owed (₹)" required><Input value={form.balance} inputMode="decimal" onChange={(e) => setForm({ ...form, balance: e.target.value })} /></Field>
                  <Field label="Interest a year (%)" required><Input value={form.rate} inputMode="decimal" onChange={(e) => setForm({ ...form, rate: e.target.value })} /></Field>
                  <Field label="Next instalment due" required>
                    <DateInput className="py-1.5 w-auto" aria-label="Next instalment due" value={form.first} onChange={(v) => setForm({ ...form, first: v })} onStateChange={dates.watch("loan-first-due", "Next instalment due")} />
                  </Field>
                  <Field label="Instalment (₹)"><Input value={form.instalment} inputMode="decimal" onChange={(e) => setForm({ ...form, instalment: e.target.value })} /></Field>
                  <Field label="Instalments left"><Input value={form.months} inputMode="numeric" onChange={(e) => setForm({ ...form, months: e.target.value })} /></Field>
                </div>
                <p className="text-3xs text-ps-hint">Give the instalment, or how many are left, or both. Take the instalment from the loan agreement.</p>
                <Button size="sm" flight={flight} onClick={() => workItOut()}>Work it out and keep it</Button>
              </div>
            )}
            {editing && <Button size="sm" variant="ghost" onClick={() => { setEditing(false); setProblem(null); }}>Back to the schedule</Button>}
          </div>
        )}

        {held && !editing && read && (
          <div className="overflow-x-auto max-h-96 border border-ps-border rounded-lg">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-ps-bg text-ps-label">
                  <th className="px-3 py-2 text-left font-semibold">No.</th><th className="px-3 py-2 text-left font-semibold">Due</th>
                  <th className="px-3 py-2 text-right font-semibold">Instalment</th><th className="px-3 py-2 text-right font-semibold">Repays the loan</th>
                  <th className="px-3 py-2 text-right font-semibold">Interest</th><th className="px-3 py-2 text-right font-semibold">Owed after</th><th className="px-3 py-2 text-left font-semibold">In the books</th>
                </tr>
              </thead>
              <tbody>
                {read.instalments.map((r) => (
                  <tr key={r.id} className="border-t border-ps-border">
                    <td className="px-3 py-1.5">{r.instalment_no}</td><td className="px-3 py-1.5 whitespace-nowrap">{formatDate(r.due_on)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{formatPaise(r.instalment_paise)}</td><td className="px-3 py-1.5 text-right tabular-nums">{formatPaise(r.principal_paise)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{formatPaise(r.interest_paise)}</td><td className="px-3 py-1.5 text-right tabular-nums">{formatPaise(r.balance_paise)}</td>
                    <td className="px-3 py-1.5 whitespace-nowrap text-ps-label">{r.paid_on ? `Paid ${formatDate(r.paid_on)}` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {uploading && (
        <CsvImportModal title={`The schedule from ${loan.lender_name}`} columns={SCHEDULE_COLUMNS} templateFilename="loan-schedule-template.csv" validateRow={scheduleRowProblems}
          everyRowOrNone="Correct the rows marked below and upload the file again. A schedule with a month left out would split every later instalment wrongly, so nothing is kept until every row can be read."
          onImport={importRows} onClose={() => setUploading(false)} />
      )}
    </Modal>
  );
}
