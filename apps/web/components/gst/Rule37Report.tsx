"use client";

import { useEffect, useMemo, useState } from "react";
import { fetchRule37Report, type Rule37Report as Rule37Data } from "@/lib/data/gst";
import { gstPeriodLabel } from "@/lib/gst/period";
import { formatDate } from "@/lib/dates/format";
import { buildMonthOptions, periodBounds } from "@/lib/gst/filingPeriod";
import { formatPaise } from "@/lib/money/format";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { failureSentence } from "@/lib/api/failureSentence";
import { OldBooksNote } from "@/components/ui/old-books-note";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import { Select } from "@/components/ui/field";

/**
 * A client's purchase bills unpaid 180 days after their date, and the input tax credit CGST Rule 37 takes back with each,
 * for a month's return, read as at the month's last day as the firm's GSTR-3B screen asks it (11-12-2026, IST: a report
 * the product already worked out, on the firm's GSTR-3B screen only, listed in Reports for one client). Every figure is the server's (`GET /api/gst-workspace/itc/rule37`): the bills, the return
 * each reversal belongs in, the totals and both readings of the section 50 interest with the server's own caveat. It
 * reports and posts nothing; the reversal is made in the return.
 */
export default function Rule37Report({ clientId }: { clientId: string }) {
  const months = useMemo(() => buildMonthOptions(), []);
  const [month, setMonth] = useState(months[months.length - 1]?.value ?? "");
  // The month's last day: a bill that crosses 180 days next week belongs in next month's answer, not this one.
  const asOf = periodBounds(month)?.end ?? "";
  const [report, setReport] = useState<Rule37Data | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!asOf) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setReport(null);
    fetchRule37Report(clientId, asOf)
      .then((r) => { if (!cancelled) setReport(r); })
      .catch((e: unknown) => { if (!cancelled) setError(failureSentence(e, "The 180-day check could not be read.", "read")); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [clientId, asOf]);

  const bills = Array.isArray(report?.bills) ? report!.bills : [];
  const list = useList(bills, {
    bill: (b) => b.bill_no,
    dated: (b) => b.bill_date,
    unpaid: (b) => b.unpaid_paise,
    days: (b) => b.days_outstanding,
    reversed: (b) => b.reverse_in_period,
    credit: (b) => b.reversal.total_paise,
  });
  return (
    <div className="space-y-3">
      <label className="flex flex-wrap items-center gap-2 text-xs text-ps-label">
        The return for
        <Select value={month} onChange={(e) => setMonth(e.target.value)}
          size="sm" className="text-ps-body w-auto">
          {months.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
        </Select>
        {asOf && <span className="text-ps-hint">as at {formatDate(asOf)}</span>}
      </label>
      {!loading && <OldBooksNote note={report?.old_books_note} />}
      {!loading && <OldBooksNote note={report?.settled_by_journal_note} />}
      {!loading && <OldBooksNote note={report?.shared_out_note} />}
      {loading ? (
        <LoadingRegion label="Checking the bills"><SkeletonText lines={4} /></LoadingRegion>
      ) : error ? (
        <p role="alert" className="text-sm text-state-problem">{error}</p>
      ) : report && bills.length === 0 ? (
        <p role="status" className="text-sm text-ps-label">
          No purchase bill of this client is unpaid 180 days after its date as at {formatDate(report.as_of || asOf)}, so Rule 37 takes no credit back.
        </p>
      ) : report ? (
        <>
          <ListSearch list={list} label="Search the bills unpaid for 180 days" of={clientId} className="px-0 pt-0" />
          <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
            <table className="w-full text-xs">
              <thead className="bg-ps-bg text-ps-label">
                <tr>
                  <SortTh list={list} by="bill" className="px-3 py-2 text-left font-semibold">Bill</SortTh>
                  <SortTh list={list} by="dated" className="px-3 py-2 text-left font-semibold">Dated</SortTh>
                  <SortTh list={list} by="unpaid" className="px-3 py-2 text-right font-semibold">Unpaid</SortTh>
                  <SortTh list={list} by="days" className="px-3 py-2 text-right font-semibold">Days</SortTh>
                  <SortTh list={list} by="reversed" className="px-3 py-2 text-left font-semibold">Reversed in</SortTh>
                  <SortTh list={list} by="credit" className="px-3 py-2 text-right font-semibold">Credit reversed</SortTh>
                  <th className="px-3 py-2 text-right font-semibold">Interest (from the invoice date)</th>
                  <th className="px-3 py-2 text-right font-semibold">Interest (from the reversal return&apos;s due date)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {list.rows.map((b) => (
                  <tr key={b.bill_id}>
                    <td className="px-3 py-2 font-mono text-ps-ink">{b.bill_no ?? "—"}</td>
                    <td className="px-3 py-2">{formatDate(b.bill_date)}</td>
                    <td className="px-3 py-2 text-right font-mono">{formatPaise(b.unpaid_paise)}</td>
                    <td className="px-3 py-2 text-right">{b.days_outstanding}</td>
                    <td className="px-3 py-2">{gstPeriodLabel(b.reverse_in_period)}</td>
                    <td className="px-3 py-2 text-right font-mono">{formatPaise(b.reversal.total_paise)}</td>
                    <td className="px-3 py-2 text-right font-mono">{formatPaise(b.interest.from_invoice_date.interest_paise ?? 0)}</td>
                    <td className="px-3 py-2 text-right font-mono" title={b.interest.from_reversal_due_date.interest_paise === null ? b.interest.from_reversal_due_date.basis : undefined}>
                      {b.interest.from_reversal_due_date.interest_paise === null ? "Not worked out" : formatPaise(b.interest.from_reversal_due_date.interest_paise)}
                    </td>
                  </tr>
                ))}

                <NoMatchRow list={list} span={8} />
              </tbody>
              <tfoot className="border-t border-ps-border font-semibold text-ps-ink">
                <tr>
                  <td className="px-3 py-2" colSpan={5}>{report.bill_count} bill{report.bill_count === 1 ? "" : "s"}</td>
                  <td className="px-3 py-2 text-right font-mono">{formatPaise(report.totals.total_paise)}</td>
                  <td className="px-3 py-2 text-right font-mono">{formatPaise(report.interest_totals.from_invoice_date_paise)}</td>
                  <td className="px-3 py-2 text-right font-mono">
                    {report.interest_totals.from_reversal_due_date_paise === null ? "—" : formatPaise(report.interest_totals.from_reversal_due_date_paise)}
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
          {(report.interest_caveats ?? []).map((c, i) => <p key={i} className="text-2xs text-ps-label">{c}</p>)}
          {bills.some((b) => b.interest.from_reversal_due_date.interest_paise === null) && (
            <p className="text-2xs text-ps-label">{bills.find((b) => b.interest.from_reversal_due_date.interest_paise === null)?.interest.from_reversal_due_date.basis}</p>
          )}
          <p className="text-2xs text-ps-hint">
            A CA reviews this before any return carries it. It reports and posts nothing; the reversal is made in the return
            for the month shown.
          </p>
        </>
      ) : null}
    </div>
  );
}
