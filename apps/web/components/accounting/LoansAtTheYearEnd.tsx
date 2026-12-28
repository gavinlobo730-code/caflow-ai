"use client";

/** What the client's loans owe at the end of a year by their schedules, and the ledgers beside them (POST-B-240). Every figure and sentence is the server's. */
import { useCallback, useEffect, useState } from "react";
import { Callout } from "@/components/ui/callout";
import { TableSkeleton } from "@/components/ui/skeleton";
import { YearPicker } from "@/components/ui/year-picker";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { currentFinancialYearLabel } from "@/lib/dateMath";
import type { LoansAtYearEndRead } from "@/lib/loans/schedule";
import { formatPaise } from "@/lib/money/format";

export function LoansAtTheYearEnd({ clientId }: { clientId: string }) {
  const [year, setYear] = useState(() => currentFinancialYearLabel());
  const [read, setRead] = useState<LoansAtYearEndRead | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    setRead(null);
    setProblem(null);
    try {
      const res = await api.loansAndDeposits.atTheYearEnd(clientId, year);
      const got = res.success ? objectWithLists<LoansAtYearEndRead>(res.data, "loans", "ledgers", "without_a_schedule", "notes") : null;
      if (!got) throw new Error(res.error ?? "The year-end figures could not be read.");
      setRead(got);
    } catch (e) {
      setProblem(failureSentence(e, "The year-end figures could not be read.", "read"));
    }
  }, [clientId, year]);
  useEffect(() => { void load(); }, [load]);

  const apart = (read?.ledgers ?? []).filter((l) => l.difference_paise !== 0);
  return (
    <section className="bg-white rounded-xl border border-ps-border shadow-sm overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b border-ps-border">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">Loans at the year end</h2>
          <p className="text-xs text-ps-hint mt-0.5">By each loan&apos;s schedule{read && <>, as at {formatDate(read.as_at)}</>}</p>
        </div>
        <YearPicker kind="fy" value={year} onChange={setYear} />
      </div>
      {problem && <div className="p-4"><Callout tone="problem">{problem}</Callout></div>}
      {!read && !problem && <TableSkeleton cols={6} bare />}
      {read && (
        <div className="p-5 space-y-4">
          {read.loans.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="bg-ps-bg text-ps-label">
                    <th className="px-3 py-2 text-left font-semibold">Loan</th><th className="px-3 py-2 text-right font-semibold">Owed</th>
                    <th className="px-3 py-2 text-right font-semibold">Due within 12 months</th><th className="px-3 py-2 text-right font-semibold">Due later</th>
                    <th className="px-3 py-2 text-right font-semibold">Interest in the year</th><th className="px-3 py-2 text-right font-semibold">Run, not yet due</th>
                  </tr>
                </thead>
                <tbody>
                  {read.loans.map((l) => (
                    <tr key={l.loan_id} className="border-t border-ps-border">
                      <td className="px-3 py-2"><span className="font-medium text-ps-ink">{l.lender_name}</span><span className="block text-3xs text-ps-hint">{l.source_words}</span></td>
                      <td className="px-3 py-2 text-right tabular-nums">{formatPaise(l.balance_paise)}</td><td className="px-3 py-2 text-right tabular-nums">{formatPaise(l.due_within_twelve_months_paise)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{formatPaise(l.due_later_paise)}</td><td className="px-3 py-2 text-right tabular-nums">{formatPaise(l.interest_in_the_year_paise)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{formatPaise(l.interest_not_yet_due_paise)}{l.interest_not_yet_due_days > 0 && <span className="block text-3xs text-ps-hint">{l.interest_not_yet_due_days} days</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <p className="text-xs text-ps-label">No loan with a repayment schedule was running in this year.</p>}
          {apart.length > 0 && (
            <Callout tone="attention" title="The books and the schedule differ">
              <ul className="space-y-1">
                {apart.map((l) => (
                  <li key={l.account_id}>{l.account_name}: {formatPaise(l.books_paise)} in the books, {formatPaise(l.schedules_paise)} by the schedule of {l.lenders.join(" and ")}, a difference of {formatPaise(Math.abs(l.difference_paise))}.</li>
                ))}
              </ul>
            </Callout>
          )}
          {read.without_a_schedule.length > 0 && (
            <Callout tone="withheld">No schedule is recorded for {read.without_a_schedule.join(", ")}, so nothing is said about {read.without_a_schedule.length === 1 ? "it" : "them"} here.</Callout>
          )}
          {read.notes.map((n) => <p key={n} className="text-3xs text-ps-label">{n}</p>)}
        </div>
      )}
    </section>
  );
}
