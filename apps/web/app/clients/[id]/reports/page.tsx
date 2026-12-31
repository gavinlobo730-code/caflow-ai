"use client";

import Link from "next/link";
import { useState } from "react";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, Star } from "lucide-react";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useLedgerSpan } from "@/lib/accounting/useLedgerSpan";
import { ReportBasisNote, ReportBasisSwitch, useReportBasis } from "@/components/accounting/books/ReportBasis";
import { useClientAccounts } from "@/components/accounting/books/useClientAccounts";
import { ReadOnlyHere } from "@/components/reports/ReadOnlyHere";
import { todayIstISO } from "@/lib/dates/format";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { GstReadOnly } from "@/components/gst/gstWorkspaceShared";

// Each is loaded only when it is opened (POST-A-133): it was part of the page's first load, whichever of them a person came for.
const FXReports = dynamic(() => import("@/components/reports/ClientFxReports").then((m) => m.FXReports), {
  ssr: false, loading: () => <LoadingRegion label="Opening the foreign-currency reports"><SkeletonText lines={4} /></LoadingRegion>,
});
const StatementAnalysisPanel = dynamic(() => import("@/components/accounting/StatementAnalysisPanel").then((m) => m.StatementAnalysisPanel), {
  ssr: false, loading: () => <LoadingRegion label="Opening the statement analysis"><SkeletonText lines={4} /></LoadingRegion>,
});
const ScheduleIIIStatements = dynamic(() => import("@/components/accounting/ScheduleIIIStatements"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the statements"><SkeletonText lines={4} /></LoadingRegion>,
});
const BudgetVsActuals = dynamic(() => import("@/components/accounting/BudgetVsActuals"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the budget"><SkeletonText lines={4} /></LoadingRegion>,
});
const ProfitAndLoss = dynamic(() => import("@/components/accounting/books/ProfitAndLoss").then((m) => m.ProfitAndLoss), {
  ssr: false, loading: () => <LoadingRegion label="Opening the profit and loss"><SkeletonText lines={4} /></LoadingRegion>,
});
const BalanceSheet = dynamic(() => import("@/components/accounting/books/BalanceSheet").then((m) => m.BalanceSheet), {
  ssr: false, loading: () => <LoadingRegion label="Opening the balance sheet"><SkeletonText lines={4} /></LoadingRegion>,
});
const CashFlow = dynamic(() => import("@/components/accounting/books/CashFlow").then((m) => m.CashFlow), {
  ssr: false, loading: () => <LoadingRegion label="Opening the cash flow"><SkeletonText lines={4} /></LoadingRegion>,
});
const TrialBalance = dynamic(() => import("@/components/accounting/books/TrialBalance").then((m) => m.TrialBalance), {
  ssr: false, loading: () => <LoadingRegion label="Opening the trial balance"><SkeletonText lines={4} /></LoadingRegion>,
});
const JournalList = dynamic(() => import("@/components/accounting/books/JournalList").then((m) => m.JournalList), {
  ssr: false, loading: () => <LoadingRegion label="Opening the journal"><SkeletonText lines={4} /></LoadingRegion>,
});
const VerifyBooks = dynamic(() => import("@/components/accounting/books/VerifyBooks").then((m) => m.VerifyBooks), {
  ssr: false, loading: () => <LoadingRegion label="Opening the check of the books"><SkeletonText lines={4} /></LoadingRegion>,
});
const LedgerDrillDown = dynamic(() => import("@/components/accounting/books/LedgerDrillDown").then((m) => m.LedgerDrillDown), {
  ssr: false, loading: () => <LoadingRegion label="Opening the ledger"><SkeletonText lines={4} /></LoadingRegion>,
});
const OverdueInterestPanel = dynamic(() => import("@/components/sales/OverdueInterestPanel"), {
  ssr: false, loading: () => <LoadingRegion label="Opening overdue interest"><SkeletonText lines={4} /></LoadingRegion>,
});
const PostDatedChequesPanel = dynamic(() => import("@/components/banking/PostDatedChequesPanel"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the cheques"><SkeletonText lines={4} /></LoadingRegion>,
});
const VendorStatementsTab = dynamic(() => import("@/components/purchases/VendorStatementsTab").then((m) => m.VendorStatementsTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening supplier statements"><SkeletonText lines={4} /></LoadingRegion>,
});
const BankReconciliation = dynamic(() => import("@/components/banking/ReconcileTab").then((m) => m.BankReconciliation), {
  ssr: false, loading: () => <LoadingRegion label="Opening the bank reconciliation"><SkeletonText lines={4} /></LoadingRegion>,
});
const StockAgeingPanel = dynamic(() => import("@/components/inventory/StockAgeing").then((m) => m.StockAgeingPanel), {
  ssr: false, loading: () => <LoadingRegion label="Opening the stock ageing"><SkeletonText lines={4} /></LoadingRegion>,
});
const AmendmentsTab = dynamic(() => import("@/components/gst/AmendmentsTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the amendments"><SkeletonText lines={4} /></LoadingRegion>,
});
const ItcRegisterTab = dynamic(() => import("@/components/gst/ItcRegisterTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the credit register"><SkeletonText lines={4} /></LoadingRegion>,
});
const MissingIrnPanel = dynamic(() => import("@/components/gst/MissingIrnPanel").then((m) => m.MissingIrnPanel), {
  ssr: false, loading: () => <LoadingRegion label="Opening the missing invoice numbers"><SkeletonText lines={4} /></LoadingRegion>,
});
const ItcTimeBarRadar = dynamic(() => import("@/components/gst/ItcTimeBarRadar").then((m) => m.ItcTimeBarRadar), {
  ssr: false, loading: () => <LoadingRegion label="Opening the credit about to lapse"><SkeletonText lines={4} /></LoadingRegion>,
});
const BooksExportCard = dynamic(() => import("@/components/reports/BooksExportCard"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the books export"><SkeletonText lines={4} /></LoadingRegion>,
});
const PaidWithoutCreditReport = dynamic(() => import("@/components/gst/PaidWithoutCreditReport"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the list"><SkeletonText lines={5} /></LoadingRegion>,
});
const MonthSummary = dynamic(() => import("@/components/reports/MonthSummary"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the month on one page"><SkeletonText lines={6} /></LoadingRegion>,
});
const ExportAndShare = dynamic(() => import("@/components/reports/ExportAndShare"), {
  ssr: false, loading: () => <LoadingRegion label="Opening export and share"><SkeletonText lines={4} /></LoadingRegion>,
});
// The customer statements carry a PDF builder, so they load on demand, as they did on the Sales tab.
// The GST returns, read only (11-12-2026, IST): the GST screen's own tabs, loaded only when one is opened, because they are
// most of that screen.
const GstReturnReport = dynamic(() => import("@/components/gst/GstReturnReport"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the return"><SkeletonText lines={4} /></LoadingRegion>,
});
// TDS and income tax, read only (11-12-2026, IST): the TDS screen and the 26AS reconciliation drawn as they are, and the
// tax computations as saved, loaded only when one is opened.
const TdsWorkspace = dynamic(() => import("@/components/tds/TdsWorkspace"), {
  ssr: false, loading: () => <LoadingRegion label="Opening TDS"><SkeletonText lines={4} /></LoadingRegion>,
});
const Form26ASRecon = dynamic(() => import("@/components/tax/Form26ASRecon"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the 26AS reconciliation"><SkeletonText lines={4} /></LoadingRegion>,
});
const SavedComputations = dynamic(() => import("@/components/tax/SavedComputations"), {
  ssr: false, loading: () => <LoadingRegion label="Reading the saved computations"><SkeletonText lines={4} /></LoadingRegion>,
});
// The rest of income tax, read only (11-12-2026, IST): the AIS review, section 32 depreciation and the book-to-tax bridge as
// a client's Tax draws them, and the section 43B(h) working as Purchases draws it.
const AisReview = dynamic(() => import("@/components/tax/AisReview"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the AIS review"><SkeletonText lines={4} /></LoadingRegion>,
});
const Section32Depreciation = dynamic(() => import("@/components/tax/Section32Depreciation"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the section 32 depreciation"><SkeletonText lines={4} /></LoadingRegion>,
});
const BookToTaxBridge = dynamic(() => import("@/components/tax/BookToTaxBridge"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the book-to-tax bridge"><SkeletonText lines={4} /></LoadingRegion>,
});
const Msme43bh = dynamic(() => import("@/components/tax/Msme43bh"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the section 43B(h) working"><SkeletonText lines={4} /></LoadingRegion>,
});
// Payroll, read only (11-12-2026, IST): the Payroll screen's own report tabs, the bonus register and the monthly review,
// loaded only when one is opened.
const PayrollSalaryRegister = dynamic(() => import("@/components/payroll/ReportsTab").then((m) => m.ReportsTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the salary register"><SkeletonText lines={4} /></LoadingRegion>,
});
const PayrollStatutory = dynamic(() => import("@/components/payroll/StatutoryTab").then((m) => m.StatutoryTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the statutory summary"><SkeletonText lines={4} /></LoadingRegion>,
});
const PayrollOutputs = dynamic(() => import("@/components/payroll/OutputsTab").then((m) => m.OutputsTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the payroll outputs"><SkeletonText lines={4} /></LoadingRegion>,
});
const BonusRegister = dynamic(() => import("@/components/payroll/BonusRegister").then((m) => m.BonusRegisterTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the bonus register"><SkeletonText lines={4} /></LoadingRegion>,
});
const MonthlyReviewReport = dynamic(() => import("@/components/payroll/MonthlyReviewReport"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the monthly review"><SkeletonText lines={4} /></LoadingRegion>,
});
// Stock, fixed assets and year end, read only (11-12-2026, IST): the stock position as at a date, the Fixed Assets screen's
// own tabs and the Year End list, loaded only when one is opened.
const StockPositionReport = dynamic(() => import("@/components/inventory/StockPositionReport"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the stock register"><SkeletonText lines={4} /></LoadingRegion>,
});
const AssetRegister = dynamic(() => import("@/components/fixed-assets/FixedAssetsWorkspace").then((m) => m.RegisterTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the asset register"><SkeletonText lines={4} /></LoadingRegion>,
});
const AssetDepreciation = dynamic(() => import("@/components/fixed-assets/DepreciationTab").then((m) => m.DepreciationTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the depreciation"><SkeletonText lines={4} /></LoadingRegion>,
});
const AssetMovementReports = dynamic(() => import("@/components/fixed-assets/AssetMovementTab").then((m) => m.AssetMovementTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the asset movement"><SkeletonText lines={4} /></LoadingRegion>,
});
const AssetVerification = dynamic(() => import("@/components/fixed-assets/VerificationTab").then((m) => m.VerificationTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the physical verification"><SkeletonText lines={4} /></LoadingRegion>,
});
const YearEndEngagements = dynamic(() => import("@/components/year-end/YearEndEngagements"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the year-end engagements"><SkeletonText lines={4} /></LoadingRegion>,
});
// The ledger of an account and the related party disclosure (11-12-2026, IST): the ledger the drill-down opens, drawn in
// the page, and the disclosure the client's Related Parties page draws, loaded only when one is opened.
const RelatedPartyReport = dynamic(() => import("@/components/related-parties/RelatedPartyDisclosure"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the related party disclosure"><SkeletonText lines={4} /></LoadingRegion>,
});
// The sales and purchase registers (11-12-2026, IST): summed by the server, loaded only when one is opened.
const DocumentRegisterReport = dynamic(() => import("@/components/reports/DocumentRegisterReport"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the register"><SkeletonText lines={4} /></LoadingRegion>,
});
// A partnership firm's, an LLP's or a proprietorship's final accounts (POST-B-173), loaded only when opened.
const FinalAccountsReport = dynamic(() => import("@/components/reports/FinalAccountsReport"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the final accounts"><SkeletonText lines={4} /></LoadingRegion>,
});
// Profit and loss by cost centre and the e-way bill register (11-12-2026, IST), loaded only when one is opened.
const CostCentresReport = dynamic(() => import("@/components/accounting/CostCentresTab").then((m) => m.CostCentresTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the cost centres"><SkeletonText lines={4} /></LoadingRegion>,
});
const ConsolidatedAccounts = dynamic(() => import("@/components/accounting/consolidation/ConsolidatedAccounts").then((m) => m.ConsolidatedAccounts), {
  ssr: false, loading: () => <LoadingRegion label="Opening the consolidated accounts"><SkeletonText lines={4} /></LoadingRegion>,
});
const EwayBillRegister = dynamic(() => import("@/components/gst/EwayBillRegister"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the e-way bills"><SkeletonText lines={4} /></LoadingRegion>,
});
const Rule37Report = dynamic(() => import("@/components/gst/Rule37Report"), {
  ssr: false, loading: () => <LoadingRegion label="Checking the bills"><SkeletonText lines={4} /></LoadingRegion>,
});
const CustomerStatements = dynamic(() => import("@/components/sales/SalesStatements"), {
  ssr: false, loading: () => <LoadingRegion label="Opening statements"><SkeletonText lines={4} /></LoadingRegion>,
});
import { useClientEntityType } from "@/lib/clients/useClientEntityType";
import { usesScheduleIII } from "@/lib/entityObligations";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { PageHeader } from "@/components/ui/page-header";
import { GROUP_ICONS, REPORTS_ACROSS_CLIENTS, REPORTS_HOME_NOTE, REPORTS_HOME_SUBTITLE, ReportHeader, ReportNotHere, useReports } from "@/components/reports/ReportsFrame";
import {
  favouriteReports, findReport, opensElsewhere, reportAt, type ReportEntry,
} from "@/lib/reports/clientReportDirectory";

/**
 * The client's reports, in one place (POST-A-680, the owner's decision of 7-12-2026), and every report OPENS here, beside the
 * list of its headings (POST-A-681, the owner's decision of 11-12-2026, IST: "reports must open in report section only").
 *
 * ONE SET OF FIGURES. A report drawn here is drawn by the same component its section drew (the Profit & Loss, the Balance
 * Sheet and the rest moved out of the Accounting page into components/accounting/books/ unchanged), so what it reads and
 * computes is the same. A report that is only ever read lives here alone: the Accounting tabs that were reports left
 * Accounting, and an old address to one of them comes here. A screen where work is done (a return approved and filed, a
 * reconciliation) keeps its own section and is listed here too; until it is drawn here, the list says where it opens.
 *
 * `?report=` names the report, a query parameter and not a new route (decision D10). The old `?view=` names of the four
 * views still open theirs, so a saved link keeps working.
 *
 * THE STARS are a per-viewer convenience kept in this browser, and the page says so: they are not the firm's record of
 * anything (scripts/a-browser-only-screen-says-so.test.ts allowlists this page with that reason).
 *
 * WHEN A REPORT IS BUILT TO LIVE HERE rather than inside a module, it must obey the rule in CLAUDE.md: no report may
 * fetch rows proportional to transaction volume. It reads a pre-aggregated table maintained by triggers
 * (account_period_balances) or a SQL function that aggregates server-side (public.cash_flow_report).
 */
export default function ClientReportsPage() {
  // Not useParams(): apps/web is a static export and Cloudflare's 200-rewrite serves the pre-rendered "_placeholder"
  // HTML for every real client URL, so useParams().id is the literal "_placeholder". useClientNav reads the real UUID
  // out of window.location.
  const { clientId } = useClientNav();
  const report = reportAt("/reports", useSearchParams());
  if (!report) return <ReportsHome clientId={clientId} />;
  return <OpenReport clientId={clientId} id={report} />;
}

// ── The Reports home ─────────────────────────────────────────────────────────

function ReportsHome({ clientId }: { clientId: string }) {
  const { groups, favourites, toggleStar } = useReports();
  const starred = favouriteReports(groups, favourites);
  return (
    // A laptop's home: every group as a card beside the list. A phone draws the headings themselves, closed, instead
    // (the list's homeOnPhone, the owner's phone check of 11-12-2026 IST), so this is hidden below lg.
    <div className="hidden p-4 sm:p-6 max-w-5xl space-y-6 lg:block">
      <PageHeader title="Reports" subtitle={REPORTS_HOME_SUBTITLE}>
        <p className="mt-1.5 text-3xs text-ps-hint">{REPORTS_HOME_NOTE}</p>
      </PageHeader>
      {starred.length > 0 && (
        <GroupCard id="favourites" title="Favourites" desc="The reports you starred" icon={Star}
          reports={starred} clientId={clientId} favourites={favourites} onToggle={toggleStar} />
      )}
      {groups.map((g) => (
        <GroupCard key={g.id} id={g.id} title={g.title} desc={g.desc} icon={GROUP_ICONS[g.id] ?? Star}
          reports={g.reports} clientId={clientId} favourites={favourites} onToggle={toggleStar} />
      ))}
      <p className="text-2xs text-ps-label">{REPORTS_ACROSS_CLIENTS}</p>
    </div>
  );
}

function GroupCard({ id, title, desc, icon: Icon, reports, clientId, favourites, onToggle }: {
  id: string; title: string; desc: string; icon: typeof Star; reports: ReportEntry[]; clientId: string;
  favourites: string[]; onToggle: (id: string) => void;
}) {
  return (
    <section aria-labelledby={`reports-${id}`} className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-5 py-4 border-b border-ps-border flex items-center gap-3">
        <div className="w-8 h-8 rounded-lg border border-brand-light bg-brand-surface flex items-center justify-center shrink-0">
          <Icon size={15} className="text-brand" aria-hidden />
        </div>
        <div className="min-w-0">
          <h3 id={`reports-${id}`} className="text-sm font-semibold text-ps-ink">{title}</h3>
          <p className="text-2xs text-ps-hint mt-0.5">{desc}</p>
        </div>
      </div>
      <ul className="divide-y divide-ps-border">
        {reports.map((r) => {
          const on = favourites.includes(r.id);
          const elsewhere = opensElsewhere(r);
          return (
            <li key={r.id} className="flex items-stretch">
              <Link href={`/clients/${clientId}/${r.href}`}
                className="flex-1 min-w-0 pl-5 pr-2 py-3 flex items-center gap-4 hover:bg-ps-bg text-left transition-colors group">
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <p className="text-sm font-medium text-ps-ink">{r.title}</p>
                    {r.statute && (
                      <span className="text-3xs font-medium px-2 py-0.5 rounded-full bg-ps-muted text-ps-label">{r.statute}</span>
                    )}
                    {elsewhere && <span className="text-3xs text-ps-hint">Opens in {elsewhere}</span>}
                  </div>
                  <p className="text-xs text-ps-label mt-0.5">{r.desc}</p>
                </div>
                <ArrowRight size={14} className="text-ps-disabled group-hover:text-ps-label shrink-0" aria-hidden />
              </Link>
              <button
                type="button"
                onClick={() => onToggle(r.id)}
                aria-pressed={on}
                aria-label={on ? `Remove ${r.title} from favourites` : `Star ${r.title}`}
                title={on ? "Remove from favourites" : "Keep at the top"}
                className="flex w-11 shrink-0 items-center justify-center hover:bg-ps-bg">
                <Star size={15} className={on ? "text-brand" : "text-ps-hint"} fill={on ? "currentColor" : "none"} aria-hidden />
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

// ── An open report ───────────────────────────────────────────────────────────

function OpenReport({ clientId, id }: { clientId: string; id: string }) {
  const { groups } = useReports();
  // ONE financial year for every report opened here, so the year a CA picks on the Trial Balance is the year the Profit &
  // Loss opens on, as it was when they were tabs of one page.
  const [financialYear, setFinancialYear] = useState(getCurrentFinancialYear());
  // One read of the client's ledger span for every report here, not one per report: each unmounts when another opens.
  const ledgerSpan = useLedgerSpan(clientId);
  const { can, resolved } = usePermissions();
  const router = useRouter();
  // QuickBooks-style drill-down: set by clicking an amount on the Trial Balance, the P&L or the Balance Sheet, and kept
  // apart from the report, so opening or closing it never touches the report underneath.
  const [drillDown, setDrillDown] = useState<{ accountId: string } | null>(null);
  const openDrillDown = (accountId: string) => setDrillDown({ accountId });
  const fy = { financialYear, onFinancialYearChange: setFinancialYear };

  const found = findReport(groups, id);
  const elsewhere = found ? opensElsewhere(found.entry) : null;
  let body: React.ReactNode;
  switch (id) {
    case "pl": body = <ProfitAndLoss clientId={clientId} {...fy} onDrillDown={openDrillDown} ledgerSpan={ledgerSpan} />; break;
    case "bs": body = <BalanceSheet clientId={clientId} {...fy} onDrillDown={openDrillDown} ledgerSpan={ledgerSpan} />; break;
    case "final-accounts": body = <FinalAccountsReport clientId={clientId} {...fy} />; break;
    case "cf": body = <CashFlow clientId={clientId} {...fy} ledgerSpan={ledgerSpan} />; break;
    case "tb": body = <TrialBalance clientId={clientId} {...fy} onDrillDown={openDrillDown} ledgerSpan={ledgerSpan} />; break;
    case "day-book": body = <JournalList clientId={clientId} {...fy} mode="day_book" />; break;
    case "journal": body = <JournalList clientId={clientId} {...fy} />; break;
    case "verify":
      // Reached by someone who may not approve the books: say so rather than load and be refused.
      body = resolved && !can("accounting", "approve") ? (
        <p role="status" className="text-sm text-ps-label">
          Verify Books runs the checks a Partner signs off, so it needs permission to approve the books, which your access does not include.
        </p>
      ) : <VerifyBooks clientId={clientId} />;
      break;
    case "budget": body = <BudgetVsActuals clientId={clientId} {...fy} />; break;
    case "schedule-iii": body = <ScheduleIIIBody clientId={clientId} />; break;
    case "statement-analysis": body = <AnalysisBody clientId={clientId} {...fy} />; break;
    case "fx": body = <FXReports clientId={clientId} {...fy} ledgerSpan={ledgerSpan} />; break;
    case "export-share": body = <ExportBody clientId={clientId} {...fy} />; break;
    case "month-on-one-page": body = <MonthSummary clientId={clientId} />; break;
    // Who owes you, what you owe, and the bank (11-12-2026, IST). The statements left Sales and Purchases for Reports; the
    // interest worklist, the post-dated cheques and the bank reconciliation are worked in their sections and drawn here
    // too, by the same components, so there is one set of figures.
    case "customer-statements": body = <CustomerStatements clientId={clientId} />; break;
    case "overdue-interest":
      // An invoice the worklist names opens on the Sales screen, where it is kept.
      body = <OverdueInterestPanel clientId={clientId}
        onOpenInvoice={(invoiceId) => router.push(`/clients/${clientId}/sales?invoice=${encodeURIComponent(invoiceId)}`)} />;
      break;
    case "pdc-received": body = <PostDatedChequesPanel clientId={clientId} direction="received" />; break;
    case "supplier-statements": body = <VendorStatementsTab clientId={clientId} />; break;
    case "pdc-issued": body = <PostDatedChequesPanel clientId={clientId} direction="issued" />; break;
    case "stock-ageing":
      body = (
        <>
          <p className="text-xs text-ps-label">
            As at today. To read it as at another day, open{" "}
            <Link href={`/clients/${clientId}/inventory?tab=ageing`} className="text-link underline hover:text-link-hover">Stock ageing in Inventory</Link>,
            which has the date.
          </p>
          <StockAgeingPanel clientId={clientId} asOf={todayIstISO()} />
        </>
      );
      break;
    // The ITC register and the amendments the filed returns owe (11-12-2026, IST): worked on the GST screen, where they stay,
    // and drawn here by the same components, the §16(4) radar above the register as it is there.
    case "itc":
      body = (
        <>
          <ItcTimeBarRadar clientId={clientId} />
          <ItcRegisterTab clientId={clientId} />
        </>
      );
      break;
    // Read only, like the returns below: a month is opened for a GSTR-1A and one is recorded on the GST screen (POST-B-097).
    case "gst-amendments": body = <GstReadOnly.Provider value><AmendmentsTab clientId={clientId} /></GstReadOnly.Provider>; break;
    // The returns, read only (the owner's rule of 11-12-2026, IST): approved, filed and worked on the GST screen, read here.
    case "gstr1": body = <GstReturnReport clientId={clientId} kind="gstr1" />; break;
    case "gstr3b": body = <GstReturnReport clientId={clientId} kind="gstr3b" />; break;
    case "gstr2b": body = <GstReturnReport clientId={clientId} kind="gstr2b" />; break;
    case "gstr9": body = <GstReturnReport clientId={clientId} kind="gstr9" />; break;
    case "gst-history": body = <GstReturnReport clientId={clientId} kind="history" />; break;
    case "rule37": body = <Rule37Report clientId={clientId} />; break;
    case "paid-without-credit": body = <PaidWithoutCreditReport clientId={clientId} {...fy} />; break;
    case "missing-irn": body = <MissingIrnPanel clientId={clientId} />; break;
    case "tds-workspace":
      body = (
        <ReadOnlyHere before="To record a deduction or a challan, prepare a statement or record a certificate,"
          link="open TDS in Compliance" href={`/clients/${clientId}/compliance/tds`}>
          <TdsWorkspace embedded />
        </ReadOnlyHere>
      );
      break;
    case "26as":
      body = (
        <ReadOnlyHere before="To upload a 26AS or run the reconciliation," link="open it in Tax" href={`/clients/${clientId}/tax/26as`}>
          <Form26ASRecon embedded />
        </ReadOnlyHere>
      );
      break;
    case "computation":
      body = (
        <ReadOnlyHere before="To run a computation, save a version or mark it reviewed," link="open Tax Computation"
          href={`/clients/${clientId}/tax/computation`}>
          <SavedComputations clientId={clientId} />
        </ReadOnlyHere>
      );
      break;
    case "ais":
      body = (
        <ReadOnlyHere before="To upload a statement or review its lines," link="open AIS Reconciliation in Tax"
          href={`/clients/${clientId}/tax?tool=ais`}>
          <AisReview clientId={clientId} />
        </ReadOnlyHere>
      );
      break;
    case "section-32":
      body = (
        <ReadOnlyHere before="To add a block, or record whether the business is one section 32(1)(iia) reaches or a block's row on the return,"
          link="open it in Tax" href={`/clients/${clientId}/tax?tool=section-32`}>
          <Section32Depreciation clientId={clientId} />
        </ReadOnlyHere>
      );
      break;
    case "book-to-tax":
      body = (
        <ReadOnlyHere before="To type a figure over one taken from the books, or set off a brought-forward loss,"
          link="open it in Tax" href={`/clients/${clientId}/tax?tool=book-to-tax`}>
          <BookToTaxBridge clientId={clientId} />
        </ReadOnlyHere>
      );
      break;
    case "msme-43bh": body = <Msme43bh clientId={clientId} {...fy} />; break;
    case "salary-register": body = <PayrollSalaryRegister clientId={clientId} />; break;
    case "payroll-statutory": body = <PayrollStatutory clientId={clientId} />; break;
    case "payroll-review": body = <MonthlyReviewReport clientId={clientId} />; break;
    case "bonus-register":
      body = (
        <ReadOnlyHere before="To record the bonus declared and paid," link="open the bonus register in Payroll"
          href={`/clients/${clientId}/payroll?tab=bonus`}>
          <BonusRegister clientId={clientId} />
        </ReadOnlyHere>
      );
      break;
    case "payroll-outputs":
      body = (
        <ReadOnlyHere before="To upload, assign or show the salary TDS certificates," link="open the outputs in Payroll"
          href={`/clients/${clientId}/payroll?tab=outputs`}>
          <PayrollOutputs clientId={clientId} />
        </ReadOnlyHere>
      );
      break;
    case "stock": body = <StockPositionReport clientId={clientId} />; break;
    case "asset-register":
      body = (
        <ReadOnlyHere before="To add, correct or dispose of an asset," link="open the register in Fixed Assets"
          href={`/clients/${clientId}/fixed-assets?tab=register`}>
          <AssetRegister clientId={clientId} />
        </ReadOnlyHere>
      );
      break;
    case "depreciation":
      body = (
        <ReadOnlyHere before="To post or reverse depreciation," link="open it in Fixed Assets"
          href={`/clients/${clientId}/fixed-assets?tab=depreciation`}>
          <AssetDepreciation clientId={clientId} />
        </ReadOnlyHere>
      );
      break;
    case "asset-movement":
      // The movement is the year's: the Fixed Assets screen picks the year above its tabs, so here it is picked above the report.
      body = (
        <div className="space-y-4">
          <FinancialYearPicker value={financialYear} onChange={setFinancialYear} ariaLabel="Asset movement financial year" />
          <AssetMovementReports clientId={clientId} financialYear={financialYear} />
        </div>
      );
      break;
    case "asset-verification":
      body = (
        <ReadOnlyHere before="To start, record or close a physical count," link="open it in Fixed Assets"
          href={`/clients/${clientId}/fixed-assets?tab=verification`}>
          <AssetVerification clientId={clientId} />
        </ReadOnlyHere>
      );
      break;
    case "year-end":
      body = (
        <ReadOnlyHere before="To open a year's close and work its adjustments, review and approval," link="open Year End"
          href={`/clients/${clientId}/year-end`}>
          <YearEndEngagements />
        </ReadOnlyHere>
      );
      break;
    case "sales-register": body = <DocumentRegisterReport clientId={clientId} kind="sales" {...fy} />; break;
    case "purchase-register": body = <DocumentRegisterReport clientId={clientId} kind="purchases" {...fy} />; break;
    case "cost-centres":
      body = (
        <ReadOnlyHere before="To add, retire or reinstate a cost centre," link="open Cost Centres in Accounting"
          href={`/clients/${clientId}/accounting?tab=cost-centres`}>
          <div className="space-y-4">
            <FinancialYearPicker value={financialYear} onChange={setFinancialYear} ariaLabel="Cost centre financial year" />
            <CostCentresReport clientId={clientId} financialYear={financialYear} />
          </div>
        </ReadOnlyHere>
      );
      break;
    case "consolidated":
      body = (
        <ReadOnlyHere before="To add a company to the group, state its year or take something out between the companies," link="open Consolidated Accounts in Accounting"
          href={`/clients/${clientId}/accounting?tab=consolidated`}>
          <ConsolidatedAccounts clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} />
        </ReadOnlyHere>
      );
      break;
    case "eway-bills": body = <EwayBillRegister clientId={clientId} />; break;
    case "ledger": body = <AccountLedger clientId={clientId} financialYear={financialYear} />; break;
    case "related-parties":
      body = (
        <ReadOnlyHere before="To link a director, partner or shareholder, or record a loan," link="open Related Parties"
          href={`/clients/${clientId}/relationships`}>
          <RelatedPartyReport clientId={clientId} part="transactions" />
        </ReadOnlyHere>
      );
      break;
    case "section-185":
      body = (
        <ReadOnlyHere before="To record a loan or link the party it was made to," link="open Related Parties"
          href={`/clients/${clientId}/relationships`}>
          <RelatedPartyReport clientId={clientId} part="section-185" />
        </ReadOnlyHere>
      );
      break;
    case "bank-rec":
      // "Go to entries" opens the Bank screen's entries, where a bank line is worked.
      body = <BankReconciliation clientId={clientId} onGoToEntries={() => router.push(`/clients/${clientId}/bank?tab=entries`)} />;
      break;
    default:
      body = found && elsewhere ? (
        <p role="status" className="text-sm text-ps-label">
          {found.entry.title} opens in {elsewhere}:{" "}
          <Link href={`/clients/${clientId}/${found.entry.href}`} className="text-link underline hover:text-link-hover">open it there</Link>.
        </p>
      ) : <ReportNotHere clientId={clientId} />;
  }

  return (
    <div className="p-4 sm:p-6 max-w-ps-data space-y-5">
      <ReportHeader id={id} />
      {body}
      {drillDown && <DrillDown clientId={clientId} financialYear={financialYear} accountId={drillDown.accountId} onClose={() => setDrillDown(null)} />}
    </div>
  );
}

/** An account's ledger over a statement. The chart of accounts is read only when a ledger is opened, for the account's name
 *  and its Edit action. */
/** The ledger of any account, chosen in the report: the drill-down's own ledger, drawn in the page and reading only. */
/** The ledger of any account. The account chosen is kept in the address (POST-A-707), so the ledger of one account can be
 *  linked, opened in a new tab and saved under "My reports"; the dates follow the year being looked at. */
function AccountLedger({ clientId, financialYear }: { clientId: string; financialYear: string }) {
  const { accounts, reload, current } = useClientAccounts(clientId);
  const params = useSearchParams();
  const router = useRouter();
  const account = params.get("account") ?? "";
  const keepAccount = (id: string) => {
    const next = new URLSearchParams(params.toString());
    if (id) next.set("account", id); else next.delete("account");
    router.replace(`?${next.toString()}`, { scroll: false });
  };
  return (
    <LedgerDrillDown inline accounts={accounts} accountsCurrent={current} clientId={clientId} financialYear={financialYear}
      initialAccountId={account} onClose={() => {}} onAccountUpdated={reload} onAccountChange={keepAccount} />
  );
}

function DrillDown({ clientId, financialYear, accountId, onClose }: {
  clientId: string; financialYear: string; accountId: string; onClose: () => void;
}) {
  const { accounts, reload, current } = useClientAccounts(clientId);
  return (
    <LedgerDrillDown
      accounts={accounts}
      accountsCurrent={current}
      clientId={clientId}
      financialYear={financialYear}
      initialAccountId={accountId}
      onClose={onClose}
      onAccountUpdated={reload}
    />
  );
}

function ExportBody({ clientId, financialYear, onFinancialYearChange }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void }) {
  const reportBasis = useReportBasis(clientId);
  return (
    <>
      <div className="flex justify-end"><ReportBasisSwitch value={reportBasis} /></div>
      <ReportBasisNote value={reportBasis} />
      <ExportAndShare basis={reportBasis.ready ? reportBasis.basis : null} clientId={clientId} financialYear={financialYear} onFinancialYearChange={onFinancialYearChange} />
      <BooksExportCard clientId={clientId} />
    </>
  );
}

function AnalysisBody({ clientId, financialYear, onFinancialYearChange }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void }) {
  const reportBasis = useReportBasis(clientId);
  return (
    <>
      <div className="flex flex-wrap items-center justify-end gap-2">
        <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange} ariaLabel="Analysis financial year" />
        <ReportBasisSwitch value={reportBasis} />
      </div>
      <ReportBasisNote value={reportBasis} />
      {reportBasis.ready && <StatementAnalysisPanel clientId={clientId} financialYear={financialYear} basis={reportBasis.basis} />}
    </>
  );
}

/** The Schedule III statements of this client, which were a firm page with a client picker until POST-A-678 (the owner's
 *  decision of 7-12-2026, IST). The firm page stays for its other clients and its all-clients view. */
function ScheduleIIIBody({ clientId }: { clientId: string }) {
  // Reached by an old link or a typed address for a client Schedule III does not bind: say so and point to the client's
  // own statements rather than draw a format that does not apply (lib/entityObligations.usesScheduleIII).
  const entity = useClientEntityType(clientId);
  if (entity.loading) {
    return (
      <LoadingRegion label="Checking what kind of entity this client is">
        <SkeletonText lines={2} />
      </LoadingRegion>
    );
  }
  if (entity.error) {
    return (
      <p role="alert" className="text-sm text-state-problem">
        This client&apos;s entity type could not be read, so whether Schedule III applies is not known. Reload to try again.
      </p>
    );
  }
  if (usesScheduleIII(entity.entityType)) return <ScheduleIIIStatements clientId={clientId} />;
  return (
    <p role="status" className="text-sm text-ps-label">
      Schedule III is the format the Companies Act prescribes for a company, and this client is not recorded as one. Its
      {" "}<Link href={`/clients/${clientId}/reports?report=pl`} className="text-link hover:text-link-hover">Profit &amp; Loss</Link> and
      {" "}<Link href={`/clients/${clientId}/reports?report=bs`} className="text-link hover:text-link-hover">Balance Sheet</Link> are here in Reports.
    </p>
  );
}
