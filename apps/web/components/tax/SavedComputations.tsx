"use client";

import { useEffect, useState } from "react";
import { api, request } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { YearPicker } from "@/components/ui/year-picker";
import { getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { failureSentence } from "@/lib/api/failureSentence";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { actWords, cited } from "@/lib/incomeTax/actWords";

/** One saved computation (tax_computation_snapshots, migration 156), as `GET /api/itr/snapshots` serves it. */
interface Snapshot {
  id: string;
  version?: number;
  regime?: string | null;
  assessment_year?: string | null;
  gross_salary_paise?: number;
  business_income_paise?: number;
  other_income_paise?: number;
  total_disallowances_paise?: number;
  taxable_income_paise?: number;
  tax_liability_paise?: number;
  advance_tax_paid_paise?: number;
  tds_deducted_paise?: number;
  net_payable_paise?: number;
  is_refund?: boolean;
  is_reviewed?: boolean;
  created_at?: string | null;
}

const REGIME: Record<string, string> = {
  new: "New regime", old: "Old regime", normal: "Company, normal rates", "115BAA": cited("Company, §115BAA"), "115BAB": cited("Company, §115BAB"),
  cooperative_society: "Co-operative society, ordinary rates", "115BAD": cited("Co-operative society, §115BAD"), "115BAE": cited("Co-operative society, §115BAE"),
};

/**
 * A client's saved tax computations for a year, read only (the owner's rule of 11-12-2026, IST: every report opens inside
 * Reports to be read, and is worked in its own section). The computation is RUN on the client's Tax Computation screen,
 * which is a working form; what can be read is what was saved from it, each version with the figures the server stored and
 * whether a CA has marked it reviewed. Nothing is computed here.
 */
export default function SavedComputations({ clientId }: { clientId: string }) {
  const [fy, setFy] = useState(getCurrentFinancialYear());
  const say = actWords(fy);
  const [rows, setRows] = useState<Snapshot[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setRows(null);
    setError(null);
    request<{ success?: boolean; data?: unknown; error?: string | null }>(
      `/api/itr/snapshots?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(fy)}`)
      .then((r) => {
        if (cancelled) return;
        if (r && r.success === false) { setError(r.error ?? "The saved computations could not be read."); return; }
        setRows(arrayOrEmpty<Snapshot>(r?.data));
      })
      .catch((e: unknown) => { if (!cancelled) setError(failureSentence(e, "The saved computations could not be read.", "read")); });
    return () => { cancelled = true; };
  }, [clientId, fy]);

  const money = (v: number | undefined) => formatPaise(v ?? 0);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-ps-label">
        Financial year <YearPicker value={fy} onChange={setFy} size="sm" className="w-auto" />
      </div>
      {error ? (
        <p role="alert" className="text-sm text-state-problem">{error}</p>
      ) : rows === null ? (
        <LoadingRegion label="Reading the saved computations"><SkeletonText lines={4} /></LoadingRegion>
      ) : rows.length === 0 ? (
        <p role="status" className="text-sm text-ps-label">
          No computation has been saved for this client for {fy}. A computation is run and saved on the client&apos;s Tax
          Computation screen.
        </p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
          <table className="w-full text-xs">
            <thead className="bg-ps-bg text-ps-label">
              <tr>
                <th className="px-3 py-2 text-left font-semibold">Version</th>
                <th className="px-3 py-2 text-left font-semibold">Saved</th>
                <th className="px-3 py-2 text-left font-semibold">Regime</th>
                <th className="px-3 py-2 text-right font-semibold">Taxable income</th>
                <th className="px-3 py-2 text-right font-semibold">Tax</th>
                <th className="px-3 py-2 text-right font-semibold">TDS</th>
                <th className="px-3 py-2 text-right font-semibold">Advance tax</th>
                <th className="px-3 py-2 text-right font-semibold">Payable or refund</th>
                <th className="px-3 py-2 text-left font-semibold">Review</th>
                <th className="px-3 py-2 text-left font-semibold">Sheet</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {rows.map((s) => (
                <tr key={s.id}>
                  <td className="px-3 py-2 font-semibold text-ps-ink">{s.version ?? "—"}</td>
                  <td className="px-3 py-2">{formatDate(s.created_at ?? null)}</td>
                  <td className="px-3 py-2">{(s.regime && REGIME[s.regime] && say(REGIME[s.regime])) ?? s.regime ?? "—"}</td>
                  <td className="px-3 py-2 text-right font-mono">{money(s.taxable_income_paise)}</td>
                  <td className="px-3 py-2 text-right font-mono">{money(s.tax_liability_paise)}</td>
                  <td className="px-3 py-2 text-right font-mono">{money(s.tds_deducted_paise)}</td>
                  <td className="px-3 py-2 text-right font-mono">{money(s.advance_tax_paid_paise)}</td>
                  <td className="px-3 py-2 text-right font-mono">
                    {s.is_refund ? `Refund ${money(Math.abs(s.net_payable_paise ?? 0))}` : money(s.net_payable_paise)}
                  </td>
                  <td className="px-3 py-2">{s.is_reviewed ? "Reviewed" : "Not yet reviewed"}</td>
                  <td className="px-3 py-2">
                    <ReportExportButtons clientId={clientId} formats={["pdf", "xlsx"]} noun="computation sheet"
                      download={(format) => api.incomeTax.computationSheet(s.id, format)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
