"use client";

/**
 * Export and share: the three statements to Excel or to the client's portal, and what has been shared. Moved out of
 * the Accounting tab's Reports part into the client's Reports page (POST-A-680) with what it reads and computes
 * unchanged; the statement analysis and the foreign-currency reports it used to drill into are views of that page now.
 */

import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Download, Share2 } from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { api } from "@/lib/api";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { UploadProgress } from "@/components/ui/upload-progress";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState } from "@/components/ui/states";
import { toast } from "@/components/ui/use-toast";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { fyDateRange } from "@/lib/accounting/statementShapes";
import { exportErrorMessage, type ExportParams, type ExportReport } from "@/lib/export/reportExport";

export default function ExportAndShare({ clientId, financialYear, onFinancialYearChange }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void }) {
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  // Exports follow the basis chosen above this card, kept in the address as the statements keep it.
  const searchParams = useSearchParams();
  const basis = (searchParams.get("basis") as "accrual" | "cash") ?? "accrual";
  const basisLabel = basis === "cash" ? "Cash" : "Accrual";

  const [sharedReports, setSharedReports] = useState<{
    id: string; report_type: string; report_label: string; financial_year: string; file_name: string; created_at: string; storage_path: string;
  }[]>([]);
  const [loadingShared, setLoadingShared] = useState(true);
  // A list that could not be read is not a client with nothing shared (POST-A-515 (d)): the empty state below would say it was.
  const [sharedFailed, setSharedFailed] = useState(false);
  const [exporting, setExporting] = useState<string | null>(null);
  const [sharing, setSharing] = useState<string | null>(null);
  const [sent, setSent] = useState<BytesSent | null>(null);
  // A report's link is being fetched: one at a time, so a second click does not open a second tab.
  const [openingReport, setOpeningReport] = useState(false);
  const [shareSuccess, setShareSuccess] = useState<string | null>(null);

  const loadShared = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setSharedFailed(false);
    try {
      const supabase = getSupabaseClient();
      const { data, error } = await supabase.from("shared_reports")
        .select("id, report_type, report_label, financial_year, file_name, created_at, storage_path")
        .eq("client_id", clientId).order("created_at", { ascending: false }).limit(20);
      if (error) throw error;
      setSharedReports(data ?? []);
    } catch {
      setSharedReports([]);
      setSharedFailed(true);
    } finally {
      setLoadingShared(false);
    }
  }, [clientId]);

  useEffect(() => { loadShared(); }, [loadShared]);

  // THE FILE IS THE SERVER'S (POST-B-171). The three statements are built by the server from the same report functions the
  // statements on screen call, as the PDF and Excel on their own tabs are, for the year and basis chosen here. This page used to
  // build its own workbook in the browser, with its own layout and the browser's copy of the Schedule III captions as a fallback.
  function serverReport(reportType: "pl" | "bs" | "trial"): { report: ExportReport; params: ExportParams } {
    const { start, end } = fyDateRange(financialYear);
    if (reportType === "pl") return { report: "profit-loss", params: { basis, start_date: start, end_date: end } };
    if (reportType === "bs") return { report: "balance-sheet", params: { basis, as_of_date: end } };
    // The trial balance for the financial year (ACC-08): the opening, the year's movement and the closing.
    return { report: "trial-balance", params: { basis, as_of_date: end, start_date: start } };
  }

  async function exportXLSX(reportType: "pl" | "bs" | "trial") {
    setExporting(reportType);
    try {
      const { report, params } = serverReport(reportType);
      await api.reportExports.download(report, "xlsx", clientId, params);
    } catch (e) {
      toast({ title: exportErrorMessage(e), variant: "destructive" });
    } finally {
      setExporting(null);
    }
  }

  async function shareToPortal(reportType: "pl" | "bs" | "trial") {
    setSharing(reportType);
    try {
      const labelMap = { pl: "Profit & Loss", bs: "Balance Sheet", trial: "Trial Balance" };
      const label = `${labelMap[reportType]} (${basisLabel}) — FY ${financialYear}`;
      const fileName = `${reportType}-${basis}-FY${financialYear}-${Date.now()}.xlsx`;

      // The very file the XLSX button downloads, made by the server; the browser only passes it on to be stored.
      const { report, params } = serverReport(reportType);
      const { blob: file } = await api.reportExports.file(report, "xlsx", clientId, params);

      // BOTH PRIVILEGED WRITES ARE THE SERVER'S. This screen used to upload to
      // Supabase Storage and insert into `shared_reports` over PostgREST, so
      // rbac() ran on neither and RLS was the only control on publishing a
      // client's statements to that client's own portal. It also did them in
      // the worst order with no cleanup — the upload first — so every refused
      // insert left an orphaned file, which is every Trial Balance share ever
      // attempted: the report_type the browser sent fell through a conditional
      // that translated only "bs", and the CHECK has always refused "trial".
      // What the table calls each report now lives in
      // `domain/reporting/shared_report.py`, so the browser names none of it.
      const form = new FormData();
      form.append("file", file, fileName);
      form.append("client_id", clientId);
      form.append("report_id", reportType);
      form.append("report_label", label);
      form.append("financial_year", financialYear);
      const res = await api.accounting.shareReport(form, setSent);
      if (!res?.success) throw new Error(res?.error || "Share failed");

      setShareSuccess(reportType);
      setTimeout(() => setShareSuccess(null), 3000);
      await loadShared();
    } catch (e) {
      toast({ title: e instanceof Error ? exportErrorMessage(e) : "Share failed", variant: "destructive" });
    } finally {
      setSent(null);
      setSharing(null);
    }
  }

  const REPORT_LINKS: { id: "pl" | "bs" | "trial"; label: string; description: string; icon: string }[] = [
    { id: "pl",    label: "Profit & Loss",  description: "Statement of P&L for FY — Schedule III Part II", icon: "📈" },
    { id: "bs",    label: "Balance Sheet",  description: "Balance Sheet as at FY end — Schedule III Part I", icon: "⚖️" },
    { id: "trial", label: "Trial Balance",  description: "Unadjusted trial balance for FY", icon: "📋" },
  ];

  return (
    <div className="space-y-5 max-w-ps-data mx-auto">
      {/* ── Financial statements ── */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-4 border-b border-ps-border">
          <div className="flex items-center justify-between gap-3">
            <p className="text-xs font-semibold text-ps-body">Financial Statements</p>
            <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange} ariaLabel="Statements financial year" />
          </div>
          <p className="text-3xs text-ps-hint mt-0.5">Export to XLSX or share directly to the client portal, for the year chosen here.</p>
        </div>
        <div className="divide-y divide-ps-border">
          {REPORT_LINKS.map((r) => (
            <div key={r.id} className="px-5 py-4 flex items-center gap-4 max-sm:flex-wrap max-sm:gap-y-3">
              <span className="text-2xl">{r.icon}</span>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-ps-ink">{r.label}</p>
                <p className="text-3xs text-ps-hint mt-0.5">{r.description}</p>
                {sharing === r.id && sent && <UploadProgress progress={sent} what="the workbook" />}
              </div>
              <div className="flex items-center gap-2 max-sm:basis-full max-sm:pl-12">
                {/* No print button on these rows (PRE-A-016). It called window.print(),
                    which prints the screen it is pressed on, so three rows each
                    printed this LIST and not the statement their row names. The
                    statements print from their own tabs (P&L, Balance Sheet,
                    Cash Flow carry a Print button there) and the Trial Balance
                    has a server PDF on its tab. */}
                <button
                  onClick={() => exportXLSX(r.id)}
                  disabled={exporting === r.id}
                  className="flex items-center gap-1.5 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label disabled:opacity-50"
                >
                  <Download size={12} />
                  {exporting === r.id ? "…" : "XLSX"}
                </button>
                <Button variant="plain" size="none"
                  onClick={() => shareToPortal(r.id)}
                  disabled={sharing === r.id}
                  className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg transition-colors disabled:opacity-50 ${
                    shareSuccess === r.id
                      ? "bg-state-ready-surface text-state-ready border border-state-ready-border"
                      : "bg-gold text-brand-dark hover:bg-gold-hover"
                  }`}
                >
                  <Share2 size={12} />
                  {sharing === r.id ? "Sharing…" : shareSuccess === r.id ? "Shared ✓" : "Share"}
                </Button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* ── Year-End ── */}
      {/* The "Year-End Close" panel that used to sit here has been REMOVED, not
          moved. It wrote firms.locked_financial_years straight from the browser
          — the very path services/year_lock_service.py was built to replace,
          because RLS let any authenticated firm user write it and the lock PIN
          was read down to the client, so a "Partner-only" control was neither.
          Migration 136 then added trg_guard_locked_fy, which raises
          'locked_financial_years can only be changed via the year-lock API
          (Partner-only)' on any direct change — so this button had been DEAD in
          production ever since, and its handler alert()ed that raw database
          error at the CA.

          It was also in the wrong place twice over: locking a year is not a
          report, and that array is FIRM-WIDE, so a control sitting inside one
          client's workspace closed the year for every client in the practice.

          The real controls: the firm-wide lock is Accounting -> Lock Year,
          which goes through the Partner-gated, PIN-verified, audited API; a
          single client's year is closed in that client's Year End section,
          which writes client_year_locks. */}

      {/* Schedule III note */}
      <div className="bg-brand-surface border border-ps-border rounded-xl px-4 py-3">
        <p className="text-xs font-semibold text-brand">Schedule III Compliance</p>
        <p className="text-2xs text-ps-body mt-1">
          P&L and Balance Sheet are structured per <strong>Companies Act 2013, Schedule III</strong> (as amended).
          Each account is placed by its type and the Schedule III caption recorded for it.
        </p>
      </div>

      {/* Shared reports history */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-4 border-b border-ps-border">
          <p className="text-xs font-semibold text-ps-body">Shared Reports</p>
          <p className="text-3xs text-ps-hint mt-0.5">Reports previously shared with this client via portal.</p>
        </div>
        {loadingShared ? (
          <TableSkeleton cols={5} rows={2} bare />
        ) : sharedFailed ? (
          <ErrorState
            className="m-4 py-6"
            title="The shared reports could not be read"
            message="This is not a client with nothing shared; try again."
            onRetry={() => { setLoadingShared(true); loadShared(); }}
          />
        ) : sharedReports.length === 0 ? (
          <EmptyState
            className="py-8"
            title="No reports shared yet"
            description="Press Share beside a report above to send it to this client's portal; it is listed here once shared."
          />
        ) : (
          <table className="w-full text-xs">
            <thead><tr className="border-b border-ps-border text-ps-label bg-ps-bg"><th className="px-5 py-2 text-left font-semibold">Report</th><th className="px-3 py-2 text-left font-semibold">FY</th><th className="px-3 py-2 text-left font-semibold">File</th><th className="px-4 py-2 text-left font-semibold">Shared On</th><th className="px-3 py-2"></th></tr></thead>
            <tbody className="divide-y divide-ps-border">
              {sharedReports.map((r) => (
                <tr key={r.id} className="hover:bg-ps-bg">
                  <td className="px-5 py-2.5 font-medium text-ps-ink">{r.report_label}</td>
                  <td className="px-3 py-2.5 text-ps-label">FY {r.financial_year}</td>
                  <td className="px-3 py-2.5 text-ps-label font-mono text-3xs truncate max-w-[130px]">{r.file_name}</td>
                  <td className="px-4 py-2.5 text-ps-hint">{formatDate(r.created_at)}</td>
                  <td className="px-3 py-2.5">
                    {/* The link is made only for someone the books are open to (POST-A-467); offered while permissions load. */}
                    {(!permissionsRead || canDo("accounting", "read")) ? (
                    <button
                      disabled={openingReport}
                      onClick={async () => {
                        // A link minted now by the server, after it has checked the report is in the caller's firm and clients.
                        setOpeningReport(true);
                        try {
                          const res = await api.accounting.sharedReportUrl(r.id);
                          if (!res?.data?.download_url) throw new Error("Could not generate download link.");
                          window.open(res.data.download_url, "_blank");
                        } catch (e) {
                          toast({ title: e instanceof Error ? e.message : "Could not generate download link.", variant: "destructive" });
                        } finally {
                          setOpeningReport(false);
                        }
                      }}
                      className="text-3xs text-link hover:underline flex items-center gap-1 disabled:opacity-50"
                    >
                      <Download size={10} /> Download
                    </button>
                    ) : <span className="text-3xs text-ps-hint">Books access needed</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
