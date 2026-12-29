"use client";

/**
 * Suppliers the client paid in the year whose GST has not come back as credit (POST-B-231). Read-only: the bills, the reasons and every figure are the server's, from the same
 * comparison with GSTR-2B the return is built on. A month nobody compared is named, so an empty list is never read as "all is well".
 */
import { useEffect, useState } from "react";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { YearPicker } from "@/components/ui/year-picker";
import { failureSentence } from "@/lib/api/failureSentence";
import { paidWithoutCreditApi, type PaidWithoutCredit } from "@/lib/api/paidWithoutCredit";
import { objectWithLists } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";

export default function PaidWithoutCreditReport({ clientId, financialYear, onFinancialYearChange }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void }) {
  const [report, setReport] = useState<PaidWithoutCredit | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setReport(null);
    setProblem(null);
    (async () => {
      try {
        const res = await paidWithoutCreditApi.read(clientId, financialYear);
        const got = res.success ? objectWithLists<PaidWithoutCredit>(res.data, "suppliers", "notes", "not_compared") : null;
        if (!got) throw new Error(res.error ?? "This list could not be read.");
        if (!cancelled) setReport(got);
      } catch (e) {
        if (!cancelled) setProblem(failureSentence(e, "This list could not be read.", "read"));
      }
    })();
    return () => { cancelled = true; };
  }, [clientId, financialYear]);

  const missed = report?.not_compared ?? [];
  return (
    <div className="space-y-4">
      <div className="w-40"><YearPicker kind="fy" value={financialYear} label="Paid in the year" onChange={onFinancialYearChange} /></div>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {!report && !problem && <LoadingRegion label="Comparing what was paid with GSTR-2B"><SkeletonText lines={5} /></LoadingRegion>}
      {report && (
        <>
          <p className="text-xs text-ps-label">{report.rule}</p>
          {missed.length > 0 && <Callout tone="withheld">Not compared with GSTR-2B, so nothing is said about their bills: {missed.join(", ")}. Upload each month&apos;s GSTR-2B under GST, GSTR-2B Recon.</Callout>}
          {(report.notes ?? []).map((n) => <p key={n} className="text-sm text-ps-label">{n}</p>)}
          {(report.suppliers ?? []).length === 0 ? (
            <p role="status" className="text-sm text-ps-body">In the months compared, no supplier paid in {report.financial_year} is without its credit.</p>
          ) : (
            <>
              <p className="text-sm text-ps-body">
                <span className="font-semibold text-ps-ink">{formatPaise(report.totals.credit_missing_paise)}</span> of credit is missing on {report.totals.bills} paid
                {report.totals.bills === 1 ? " bill" : " bills"} of {report.totals.suppliers} {report.totals.suppliers === 1 ? "supplier" : "suppliers"}.
              </p>
              <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
                <table className="w-full text-sm">
                  <thead className="bg-ps-bg text-xs text-ps-label">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">Supplier and bill</th><th className="px-3 py-2 text-left font-medium">Why there is no credit</th>
                      <th className="px-3 py-2 text-left font-medium">Last paid</th><th className="px-3 py-2 text-right font-medium">Paid</th>
                      <th className="px-3 py-2 text-right font-medium">Credit missing</th>
                    </tr>
                  </thead>
                  {report.suppliers.map((s) => (
                    <tbody key={`${s.supplier}-${s.gstin ?? ""}`} className="border-t border-ps-border">
                      <tr className="bg-ps-bg font-medium text-ps-ink">
                        <td className="px-3 py-2" colSpan={2}>{s.supplier}<span className="ml-2 text-xs font-normal text-ps-hint">{s.gstin ?? "No GSTIN recorded"}</span></td>
                        <td className="px-3 py-2">{formatDate(s.last_paid_on)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{formatPaise(s.paid_paise)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{formatPaise(s.credit_missing_paise)}</td>
                      </tr>
                      {(s.bills ?? []).map((b) => (
                        <tr key={b.bill_id} className="border-t border-ps-border text-ps-body">
                          <td className="px-3 py-2 pl-6">{b.bill_no}, {formatDate(b.bill_date)}</td><td className="px-3 py-2">{b.why}</td><td className="px-3 py-2">{formatDate(b.last_paid_on)}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{formatPaise(b.paid_paise)}</td><td className="px-3 py-2 text-right tabular-nums">{formatPaise(b.credit_missing_paise)}</td>
                        </tr>
                      ))}
                    </tbody>
                  ))}
                </table>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
