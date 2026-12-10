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
import { plBucket, bsBucket } from "@/lib/accounting/scheduleIiiCaptions";
import { buildWorkbook, moneyCell } from "@/lib/export/xlsx";
import { formatDate } from "@/lib/dates/format";
import { fyDateRange, type TBApiData, type PLApiLine, type PLApiData, type BSApiSection, type BSApiData } from "@/lib/accounting/statementShapes";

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

  // Build report rows from the backend reporting engine — the SAME API the
  // on-screen reports use — so exported figures match the screen exactly for the
  // selected basis. No journal aggregation in the browser (single source of truth).
  async function buildReportSheet(
    reportType: "pl" | "bs" | "trial",
  ): Promise<{ rows: Record<string, string | number | null>[]; sheetName: string;
              moneyColumns: string[] }> {
    const { start, end } = fyDateRange(financialYear);
    // A NUMBER, not a string. `json_to_sheet` types the cell from the JS
    // value, so `.toFixed(2)` made a TEXT cell and `=SUM()` on the amount
    // column of an exported trial balance returned 0 — silently, because
    // SheetJS writes no `ignoredErrors` so Excel shows no warning either.
    const money = moneyCell;
    // A READ THAT FAILED IS NOT A REPORT OF ZEROS (POST-A-360). Each branch used to export `d?.total ?? 0` over a refused or empty
    // answer, so a sheet of nil figures left the building under the client's name; now the export is refused in words instead.
    const refuse = (what: string): never => {
      throw new Error(`The ${what} could not be read, so nothing was exported. Try again in a moment.`);
    };

    if (reportType === "trial") {
      // ACC-08. `start` as well as `end`, because this function's own contract
      // is that "exported figures match the screen exactly" — and the screen
      // now asks for the financial year rather than everything up to its last
      // day. Without it the export would keep showing every prior year's
      // revenue under a sheet named for one year.
      const res = (await api.accounting.trialBalance({
        basis, as_of_date: end, start_date: start, client_id: clientId })) as
        { success: boolean; data: TBApiData | null };
      const d = res.success && res.data ? res.data : refuse("trial balance");
      const periodic = !!d?.start_date;
      const rows: Record<string, string | number | null>[] = (d?.lines ?? []).map((l) => ({
        "Account Code": l.account_code, "Account Name": l.account_name, "Type": l.account_type,
        ...(periodic ? {
          "Opening Dr (₹)": money(l.opening_debit_paise ?? 0),
          "Opening Cr (₹)": money(l.opening_credit_paise ?? 0),
          "Period Dr (₹)": money(l.period_debit_paise ?? 0),
          "Period Cr (₹)": money(l.period_credit_paise ?? 0),
        } : {}),
        "Debit (₹)": money(l.total_debit_paise), "Credit (₹)": money(l.total_credit_paise),
      }));
      rows.push({
        "Account Code": "TOTAL", "Account Name": "", "Type": "",
        "Debit (₹)": money(d?.total_debit_paise ?? 0), "Credit (₹)": money(d?.total_credit_paise ?? 0),
      });
      // The Dr/Cr pairs only exist on the periodic view, so the money list
      // is built from the same condition rather than stated twice.
      return { rows, sheetName: `Trial Balance ${basisLabel}`.slice(0, 31),
               moneyColumns: [
                 ...(periodic ? ["Opening Dr (₹)", "Opening Cr (₹)",
                                 "Period Dr (₹)", "Period Cr (₹)"] : []),
                 "Debit (₹)", "Credit (₹)"] };
    }

    if (reportType === "pl") {
      const res = (await api.accounting.profitLoss({ basis, start_date: start, end_date: end, client_id: clientId })) as
        { success: boolean; data: PLApiData | null };
      // The three sections are checked here, where the answer is read: `d?.revenue.lines` passed `{}` to the read and threw there.
      const d = res.success && res.data && res.data.revenue && res.data.cost_of_sales && res.data.operating_expenses
        ? res.data : refuse("profit and loss");
      const rows: Record<string, string | number | null>[] = [];
      // Prefer the backend's own Schedule III caption (single source of
      // truth); plBucket() is only a fallback for the brief window where the
      // frontend has redeployed ahead of the backend.
      const captionOf = (l: PLApiLine, type: string) => l.schedule_iii_caption ?? plBucket(type, l.account_subtype ?? null);
      for (const l of d.revenue.lines ?? [])
        rows.push({ "Schedule III Category": captionOf(l, "Revenue"), "Account Code": l.account_code ?? "", "Account Name": l.account_name, "Type": "Revenue", "Amount (₹)": money(l.amount_paise) });
      rows.push({ "Schedule III Category": "", "Account Code": "", "Account Name": "Total Revenue", "Type": "", "Amount (₹)": money(d.revenue.total_paise ?? 0) });
      // Cost of Goods Sold — own section, separate from operating_expenses
      // (see PLApiData above); both bucket into "Cost of Materials Consumed"
      // via the shared caption, so must be exported alongside
      // operating_expenses or the XLSX undercounts Total Expenses the same
      // way the on-screen P&L did.
      for (const l of d.cost_of_sales.lines ?? [])
        rows.push({ "Schedule III Category": captionOf(l, "Expense"), "Account Code": l.account_code ?? "", "Account Name": l.account_name, "Type": "Expense", "Amount (₹)": money(l.amount_paise) });
      for (const l of d.operating_expenses.lines ?? [])
        rows.push({ "Schedule III Category": captionOf(l, "Expense"), "Account Code": l.account_code ?? "", "Account Name": l.account_name, "Type": "Expense", "Amount (₹)": money(l.amount_paise) });
      rows.push({ "Schedule III Category": "", "Account Code": "", "Account Name": "Total Expenses", "Type": "", "Amount (₹)": money((d.cost_of_sales.total_paise ?? 0) + (d.operating_expenses.total_paise ?? 0)) });
      rows.push({ "Schedule III Category": "", "Account Code": "", "Account Name": "Net Profit", "Type": "", "Amount (₹)": money(d?.net_profit_paise ?? 0) });
      return { rows, sheetName: `P&L ${basisLabel}`.slice(0, 31),
               moneyColumns: ["Amount (₹)"] };
    }

    const res = (await api.accounting.balanceSheet({ basis, as_of_date: end, client_id: clientId })) as
      { success: boolean; data: BSApiData | null };
    const d = res.success && res.data ? res.data : refuse("balance sheet");
    const rows: Record<string, string | number | null>[] = [];
    const section = (secs: BSApiSection[] | undefined, type: string) => {
      for (const s of secs ?? []) for (const l of s.lines ?? [])
        // The same caption the screen groups by — an export that classified
        // differently from the statement it was exported from is worse than no
        // export, because it is the copy that leaves the building.
        rows.push({ "Schedule III Category": l.schedule_iii_caption ?? bsBucket(type, l.account_subtype ?? null), "Account Code": l.account_code ?? "", "Account Name": l.account_name, "Type": type, "Amount (₹)": money(l.balance_paise) });
    };
    section(d?.assets, "Asset");
    rows.push({ "Schedule III Category": "", "Account Code": "", "Account Name": "Total Assets", "Type": "", "Amount (₹)": money(d?.total_assets_paise ?? 0) });
    section(d?.liabilities, "Liability");
    section(d?.equity, "Equity");
    rows.push({ "Schedule III Category": "", "Account Code": "", "Account Name": "Total Equity & Liabilities", "Type": "", "Amount (₹)": money(d?.total_liabilities_equity_paise ?? 0) });
    return { rows, sheetName: `Balance Sheet ${basisLabel}`.slice(0, 31),
             moneyColumns: ["Amount (₹)"] };
  }

  async function exportXLSX(reportType: "pl" | "bs" | "trial") {
    setExporting(reportType);
    try {
      // Not `.default` — xlsx 0.18.5 resolves through its "module" entry
      // (xlsx.mjs), which has no default export, so `.default` is `undefined`
      // and `buildWorkbook(XLSX, ...)` throws reading `XLSX.utils`. The
      // namespace object IS `typeof import("xlsx")`, which is what
      // `buildWorkbook` (lib/export/xlsx.ts) declares its first parameter as.
      const XLSX = await import("xlsx");
      const { rows, sheetName, moneyColumns } = await buildReportSheet(reportType);
      const wb = buildWorkbook(XLSX, { rows, moneyColumns, sheetName });
      const base = reportType === "pl" ? "PL" : reportType === "bs" ? "BalanceSheet" : "Trial-Balance";
      XLSX.writeFile(wb, `${base}-FY${financialYear}-${basisLabel}.xlsx`);
    } catch (e) {
      toast({ title: e instanceof Error ? e.message : "Export failed", variant: "destructive" });
    } finally {
      setExporting(null);
    }
  }

  async function shareToPortal(reportType: "pl" | "bs" | "trial") {
    setSharing(reportType);
    try {
      // See the identical comment in exportXLSX — no `.default` here either.
      const XLSX = await import("xlsx");
      const labelMap = { pl: "Profit & Loss", bs: "Balance Sheet", trial: "Trial Balance" };
      const label = `${labelMap[reportType]} (${basisLabel}) — FY ${financialYear}`;
      const fileName = `${reportType}-${basis}-FY${financialYear}-${Date.now()}.xlsx`;

      // Same backend-sourced report as the on-screen view and the XLSX export.
      // Building the workbook here is FORMATTING of figures the server already
      // computed; what the browser must not hold is the ability to write to a
      // storage bucket and insert a row saying a client may read it.
      const { rows, sheetName, moneyColumns } = await buildReportSheet(reportType);
      const wb = buildWorkbook(XLSX, { rows, moneyColumns, sheetName });
      const buf = XLSX.write(wb, { type: "array", bookType: "xlsx" }) as ArrayBuffer;
      const file = new Blob([buf], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });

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
      toast({ title: e instanceof Error ? e.message : "Share failed", variant: "destructive" });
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
