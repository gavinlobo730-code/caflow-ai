"use client";

/**
 * Schedule III Financial Statements
 * Formats Balance Sheet and P&L as per Companies Act 2013, Schedule III
 * Reference: Section 129 of the Companies Act 2013 read with Schedule III
 *
 * One component, two places (POST-A-678, the owner's decision of 7-12-2026, IST). Given a client it is the Schedule III
 * view of that client's Reports: no client picker, no page header of its own, and the client workspace's print header
 * names the client. Given none it is the firm page at /accounting/schedule-iii, which keeps its client picker and its
 * all-clients view for the firm.
 */

import { useState, useEffect, useCallback } from "react";
import { Printer, AlertTriangle } from "lucide-react";
// xlsx is fetched by the export click below and is NOT imported here: a static
// `import * as XLSX from "xlsx"` put SheetJS (135 KB gzip) in this page's first
// load for a button most visits never press. Namespace object, never `.default`
// (scripts/a-dynamic-xlsx-import-has-no-default.test.ts); the rule that no file
// imports it statically is scripts/the-spreadsheet-library-is-not-in-the-first-load.test.ts.
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StatementSkeleton, LoadingRegion } from "@/components/ui/skeleton";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { DivisionIiBalanceSheet, DivisionIiNotes, DivisionIiProfitAndLoss } from "@/components/accounting/DivisionIiStatement";
import { FrameworkPanel, PlacementPanel } from "@/components/accounting/IndAsPanels";
import { EarningsPerShare } from "@/components/accounting/EarningsPerShare";
import type { EarningsPerShareBlock } from "@/lib/accounting/earningsPerShare";
import { ColumnHeads, GrandTotal, ProfitSteps, SectionTable } from "@/components/accounting/statementSections";
import type { AccountingFramework, DivisionIiDocument, StatementLine, StatementSection } from "@/lib/accounting/divisionIi";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { CLIENT_LIST_UNREAD } from "@/lib/clients/clientListUnread";
import { getFirmId } from "@/lib/data/getFirmId";
import { api } from "@/lib/api";
import { currentFinancialYearLabel } from "@/lib/dateMath";
import { Callout } from "@/components/ui/callout";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { PageHeader } from "@/components/ui/page-header";

// Financial year helpers — FY runs April 1 to March 31 (Indian fiscal year).
//
// A FUNCTION, not a module constant. Read at load, the FY options were frozen
// for the life of the tab, so a tab open across the small hours of 1 April kept
// offering the year that had just ended as "current" — on the screen that
// builds the year-end statements. currentFinancialYearLabel is the one
// implementation of the April-to-March rule; this takes its first half rather
// than restating the month test a fourth time.
function currentFyYear(): number {
  return Number(currentFinancialYearLabel().slice(0, 4));
}
function fyOptions() {
  const y0 = currentFyYear();
  return [y0, y0 - 1, y0 - 2].map((y) => ({
    label: `FY ${y}-${String(y + 1).slice(2)}`,
    start: `${y}-04-01`,
    end: `${y + 1}-03-31`,
  }));
}

interface Client {
  id: string;
  name: string;
  // Read so the picker can show and search them (POST-A-487).
  pan?: string | null;
  gstin?: string | null;
}

/** Whether this document has a comparative column at all, and why not. */
interface Comparatives {
  present: boolean;
  period: { fy_start: string | null; fy_end: string | null } | null;
  reason: string | null;
}

// ─── Data fetching ────────────────────────────────────────────────────────────


interface ScheduleData {
  /** Division II's document for a company that follows Ind AS, drawn from as it is; null for every other client (POST-B-342). */
  divisionIi: DivisionIiDocument | null;
  /** Which standards this client's statements follow. Absent for "All clients". */
  framework: AccountingFramework | null;
  balanceSheet: {
    equityAndLiabilities: StatementSection[];
    assets: StatementSection[];
    totalEquityLiab: number;
    totalAssets: number;
    isBalanced: boolean;
    totalEquityLiabPrior: number | null;
    totalAssetsPrior: number | null;
  };
  profitAndLoss: {
    revenue: StatementSection[];
    expenses: StatementSection[];
    totalRevenue: number;
    totalExpenses: number;
    /** Part II, V and VI. Null where the server is a release behind this page: the two rows are then left out. */
    beforeExceptional: number | null;
    exceptional: number | null;
    profitBeforeTax: number;
    taxExpense: number;
    profitAfterTax: number;
    totalRevenuePrior: number | null;
    totalExpensesPrior: number | null;
    beforeExceptionalPrior: number | null;
    exceptionalPrior: number | null;
    profitBeforeTaxPrior: number | null;
    taxExpensePrior: number | null;
    profitAfterTaxPrior: number | null;
  };
  comparatives: Comparatives;
  /** A company's own, in Division I. Absent for every other client and for "All clients". */
  earningsPerShare: EarningsPerShareBlock | null;
}

// Backend Schedule III response (domain.reporting.schedule_iii). Amounts are
// authoritative, accrual, and already grouped into the statutory captions
// server-side (Companies Act 2013, Schedule III). The UI only renders.
interface ApiSection {
  heading: string; lines: StatementLine[]; total_paise: number; total_label?: string;
  prior_total_paise?: number | null;
}
interface ScheduleApiData {
  division?: "II";
  framework?: AccountingFramework;
  balance_sheet: {
    equity_and_liabilities: ApiSection[];
    assets: ApiSection[];
    total_equity_liabilities_paise: number;
    total_assets_paise: number;
    is_balanced: boolean;
    total_equity_liabilities_prior_paise?: number | null;
    total_assets_prior_paise?: number | null;
  };
  profit_and_loss: {
    revenue: ApiSection[];
    expenses: ApiSection[];
    total_revenue_paise: number;
    total_expenses_paise: number;
    profit_before_exceptional_paise?: number;
    exceptional_items_paise?: number;
    profit_before_tax_paise: number;
    tax_expense_paise: number;
    profit_after_tax_paise: number;
    total_revenue_prior_paise?: number | null;
    total_expenses_prior_paise?: number | null;
    profit_before_exceptional_prior_paise?: number | null;
    exceptional_items_prior_paise?: number | null;
    profit_before_tax_prior_paise?: number | null;
    tax_expense_prior_paise?: number | null;
    profit_after_tax_prior_paise?: number | null;
  };
  comparatives: Comparatives;
  earnings_per_share?: EarningsPerShareBlock;
}

const toSection = (s: ApiSection): StatementSection => ({
  heading: s.heading,
  lines: s.lines,
  total_paise: s.total_paise,
  totalLabel: s.total_label,
  prior_total_paise: s.prior_total_paise ?? null,
});

async function fetchScheduleData(
  clientId: string | null,
  fyStart: string,
  fyEnd: string
): Promise<ScheduleData> {
  // Schedule III is computed ENTIRELY server-side (CLAUDE.md: zero business
  // logic in the frontend) — statutory statements are accrual (Companies Act
  // §128). clientId=null returns the firm-wide ("All Clients") consolidation.
  const scope: Record<string, string> = { fy_start: fyStart, fy_end: fyEnd };
  if (clientId) scope.client_id = clientId;
  const res = (await api.accounting.scheduleIii(scope)) as {
    success: boolean; data: ScheduleApiData | null; error: string | null;
  };
  if (!res.success || !res.data) throw new Error(res.error ?? "Failed to load Schedule III");
  const d = res.data;
  // An answer that does not carry both statements as lists is said in words, not as the browser's own message about a missing field.
  const bs = d.balance_sheet, pl = d.profit_and_loss;
  if (!bs || !pl || !Array.isArray(bs.equity_and_liabilities) || !Array.isArray(bs.assets)
      || !Array.isArray(pl.revenue) || !Array.isArray(pl.expenses)) {
    throw new Error("The server's answer did not carry the Balance Sheet and the Statement of Profit and Loss, so nothing is shown. Try again.");
  }
  return {
    divisionIi: d.division === "II" ? d as unknown as DivisionIiDocument : null,
    framework: d.framework ?? null,
    balanceSheet: {
      equityAndLiabilities: d.balance_sheet.equity_and_liabilities.map(toSection),
      assets: d.balance_sheet.assets.map(toSection),
      totalEquityLiab: d.balance_sheet.total_equity_liabilities_paise,
      totalAssets: d.balance_sheet.total_assets_paise,
      isBalanced: d.balance_sheet.is_balanced,
      totalEquityLiabPrior: d.balance_sheet.total_equity_liabilities_prior_paise ?? null,
      totalAssetsPrior: d.balance_sheet.total_assets_prior_paise ?? null,
    },
    profitAndLoss: {
      revenue: d.profit_and_loss.revenue.map(toSection),
      expenses: d.profit_and_loss.expenses.map(toSection),
      totalRevenue: d.profit_and_loss.total_revenue_paise,
      totalExpenses: d.profit_and_loss.total_expenses_paise,
      beforeExceptional: d.profit_and_loss.profit_before_exceptional_paise ?? null,
      exceptional: d.profit_and_loss.exceptional_items_paise ?? null,
      beforeExceptionalPrior: d.profit_and_loss.profit_before_exceptional_prior_paise ?? null,
      exceptionalPrior: d.profit_and_loss.exceptional_items_prior_paise ?? null,
      profitBeforeTax: d.profit_and_loss.profit_before_tax_paise,
      taxExpense: d.profit_and_loss.tax_expense_paise,
      profitAfterTax: d.profit_and_loss.profit_after_tax_paise,
      totalRevenuePrior: d.profit_and_loss.total_revenue_prior_paise ?? null,
      totalExpensesPrior: d.profit_and_loss.total_expenses_prior_paise ?? null,
      profitBeforeTaxPrior: d.profit_and_loss.profit_before_tax_prior_paise ?? null,
      taxExpensePrior: d.profit_and_loss.tax_expense_prior_paise ?? null,
      profitAfterTaxPrior: d.profit_and_loss.profit_after_tax_prior_paise ?? null,
    },
    comparatives: d.comparatives,
    earningsPerShare: d.earnings_per_share ?? null,
  };
}

// ─── UI components ────────────────────────────────────────────────────────────

/**
 * `allClients` names the slow case rather than leaving the skeleton to speak
 * for itself (sweep-accounting-hub-2-06). "All Clients" consolidates every
 * client the caller may read into one Balance Sheet and P&L (current AND
 * prior period — four reports), and even with the backend's bounded
 * account_period_balances read (domain/reporting/service.py), a firm with a
 * large book can still take real time. A bare skeleton gives no sign the wait
 * is expected rather than stuck, which is what made the old full-ledger-replay
 * timeout read as a frozen screen instead of a slow one.
 */
function LoadingSpinner({ allClients, inClient }: { allClients: boolean; inClient: boolean }) {
  return (
    <LoadingRegion label="Loading the statements" className={inClient ? "space-y-4" : "p-4 sm:p-6 max-w-5xl mx-auto space-y-4"}>
      <div className="h-6 bg-white/[0.08] rounded w-64 animate-pulse" />
      <div className="h-10 bg-ps-muted rounded w-64 animate-pulse" />
      {allClients && (
        <div className="flex items-start gap-2 px-4 py-2.5 rounded-lg text-xs bg-ps-bg border border-ps-border text-ps-label">
          <AlertTriangle size={13} className="text-ps-hint flex-shrink-0 mt-0.5" />
          <span>
            Consolidating financial statements across every client you can see
            — for a large practice this can take noticeably longer than a
            single client&apos;s statements.
          </span>
        </div>
      )}
      <div className="grid grid-cols-2 gap-6">
        <StatementSkeleton sections={2} rowsPerSection={3} />
        <StatementSkeleton sections={2} rowsPerSection={3} />
      </div>
    </LoadingRegion>
  );
}

// ─── Main page ────────────────────────────────────────────────────────────────

export default function ScheduleIIIStatements({ clientId: fixedClientId }: { clientId?: string } = {}) {
  const inClient = !!fixedClientId;
  const [fyIndex, setFyIndex] = useState(0);
  const [clients, setClients] = useState<Client[]>([]);
  const [clientsFailed, setClientsFailed] = useState(false);
  const [clientId, setClientId] = useState<string>(fixedClientId ?? "all");
  const [data, setData] = useState<ScheduleData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fy = fyOptions()[fyIndex];

  // Load clients once, for the firm page's picker. Inside a client there is no picker to fill.
  useEffect(() => {
    if (inClient) return;
    const sb = getSupabaseClient();
    getFirmId()
      .then(async (fid) => {
        // Paged for the same reason as the payroll screens': a firm-wide
        // client read stops at PostgREST's ~1000-row cap with no error, and a
        // client past it simply cannot be selected — the screen looks complete
        // and the mapping for that client is unreachable. The name ordering is
        // applied to the rows that come back, because selectAll orders by its
        // own key inside the paged query.
        const { data: cls, error } = await selectAll(() => sb
          .from("clients")
          .select("id, client_name, pan, gstin")
          .eq("firm_id", fid)
          .eq("is_internal", false)
          .order("id"));
        // The pager hands a failure back as `error` and does not throw: a read that stopped partway is not the firm's clients.
        if (error) throw error;
        setClients(((cls ?? []) as { id: string; client_name: string; pan: string | null; gstin: string | null }[])
          .map((c) => ({ id: c.id, name: c.client_name, pan: c.pan, gstin: c.gstin }))
          .sort((a, b) => a.name.localeCompare(b.name)));
      })
      // Said beside the picker, whose only choice is otherwise "All Clients": a list that could not be read is not a firm with one view.
      .catch(() => setClientsFailed(true));
  }, [inClient]);

  const loadData = useCallback(() => {
    setLoading(true);
    setError(null);
    // Another client's or year's statements are not these: a read that fails leaves nothing to export (POST-A-464).
    setData(null);
    fetchScheduleData(clientId === "all" ? null : clientId, fy.start, fy.end)
      .then(setData)
      .catch((e: Error) => setError(e.message ?? "Failed to load data"))
      .finally(() => setLoading(false));
  }, [clientId, fy.start, fy.end]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // After the CA records the standards or places an account, the statements are read again in place, so the list being worked down stays open.
  const refresh = useCallback(() => {
    fetchScheduleData(clientId === "all" ? null : clientId, fy.start, fy.end)
      .then((d) => { setData(d); setError(null); })
      .catch((e: Error) => setError(e.message ?? "Failed to load data"));
  }, [clientId, fy.start, fy.end]);

  const pl = data?.profitAndLoss;
  const bs = data?.balanceSheet;
  const isBalanced = bs?.isBalanced ?? false;
  const divisionIi = data?.divisionIi ?? null;
  const act = divisionIi ? "Companies Act 2013, Schedule III, Division II (Ind AS)" : "Companies Act 2013, Schedule III";
  const thisYearEnd = `As at 31 Mar ${Number(fy.start.split("-")[0]) + 1}`;
  const thisYear = `Year ended 31 Mar ${Number(fy.start.split("-")[0]) + 1}`;
  // Whether there IS a preceding period, decided by the document rather than by
  // whether a number happens to be present. Schedule III General Instructions
  // para 5 requires comparatives for all items and excepts only a company's
  // first financial statements after incorporation; where the exception
  // applies, the column is absent rather than blank, because a blank column
  // reads as nil.
  const showPrior = data?.comparatives?.present ?? false;
  const priorLabel = showPrior && data?.comparatives?.period?.fy_end
    ? `As at 31 Mar ${data.comparatives.period.fy_end.slice(0, 4)}`
    : null;

  const priorYear = showPrior && data?.comparatives?.period?.fy_end
    ? `Year ended 31 Mar ${data.comparatives.period.fy_end.slice(0, 4)}`
    : null;

  if (loading) return <LoadingSpinner allClients={clientId === "all"} inClient={inClient} />;

  return (
    <div className={inClient ? "space-y-6 print:space-y-4" : "p-4 sm:p-6 max-w-5xl mx-auto space-y-6 print:p-2 print:space-y-4"}>
      {/* Header: the firm page's own. Inside a client the Reports view names the statements above this. */}
      {!inClient && (
        <PageHeader
          back={{ href: "/accounting", label: "Accounting" }}
          title="Schedule III — Financial Statements"
          subtitle={<>As per Companies Act 2013, Schedule III — {fy.label}</>}
          className="print:hidden"
        />
      )}

      {/* Print heading */}
      <div className="hidden print:block text-center mb-4">
        <h1 className="text-2xl font-bold">Schedule III Financial Statements</h1>
        <p className="text-sm text-ps-label mt-1">As per Companies Act 2013, Schedule III | {fy.label}</p>
        {/* Whose statements these are. The page is firm-level and the shell's
            print header names a client only inside a client workspace, so a
            printout of "All Clients" or of one client said so nowhere. */}
        {!inClient && (
          <p className="text-sm font-medium text-ps-ink mt-1">
            {clientId === "all" ? "All clients (consolidated)" : (clients.find((c) => c.id === clientId)?.name ?? "")}
          </p>
        )}
      </div>

      {/* Controls */}
      <div className="flex flex-wrap gap-4 items-end print:hidden">
        <div>
          <label className="block text-xs text-ps-label mb-1">Financial Year</label>
          <select aria-label="Financial Year"
            value={fyIndex}
            onChange={(e) => setFyIndex(Number(e.target.value))}
            className="px-3 py-1.5 text-sm border border-ps-border rounded-md focus:outline-none focus:ring-2 focus:ring-brand"
          >
            {fyOptions().map((f, i) => (
              <option key={f.label} value={i}>{f.label}</option>
            ))}
          </select>
        </div>
        {!inClient && (<div>
          <label className="block text-xs text-ps-label mb-1">Client</label>
          <div className="min-w-[200px]">
            <ClientLookup
              clients={clients}
              value={clientId === "all" ? "" : clientId}
              onChange={(id) => setClientId(id || "all")}
              clearable
              placeholder="All Clients"
              ariaLabel="Client"
            />
            {clientsFailed && <p role="alert" className="mt-1 text-2xs text-state-problem">{CLIENT_LIST_UNREAD}</p>}
          </div>
        </div>)}
        <button
          onClick={() => window.print()}
          className="flex items-center gap-2 px-4 py-1.5 text-sm bg-gold text-brand-dark rounded-md hover:bg-gold-hover transition-colors"
        >
          <Printer size={15} /> Print
        </button>
        {/* The PDF and the spreadsheet are built by the server from the same statements (POST-B-171), for one client: the "All
            clients" consolidation adds unrelated businesses together and is not a document that carries a client's name. */}
        {clientId === "all" ? (
          <span className="text-2xs text-ps-hint">Choose a client to download the statements.</span>
        ) : (
          <ReportExportButtons report="schedule-iii" clientId={clientId} formats={["pdf", "xlsx"]}
            params={{ start_date: fy.start, end_date: fy.end }} noun="statements" disabled={!data} />
        )}
      </div>

      {/* A failed fetch (a timed-out "All Clients" read among them) used to
          leave the CA with nothing but the message — no way back to a fresh
          attempt short of touching a control that happens to re-trigger
          loadData. The button calls the same loadData this screen already
          re-runs on every filter change, so a retry is not a special path. */}
      {error && (
        <Callout tone="problem">
          <div className="flex items-center justify-between gap-3">
            <span>{error}</span>
            <button
              onClick={loadData}
              className="shrink-0 px-3 py-1 text-xs font-semibold border border-current rounded-md hover:bg-white/50 transition-colors"
            >
              Try again
            </button>
          </div>
        </Callout>
      )}

      {data?.framework && <FrameworkPanel key={`${data.framework.framework}|${data.framework.ind_as_from_fy}`} held={data.framework} onSaved={refresh} />}
      {divisionIi && <PlacementPanel placement={divisionIi.placement} onMoved={refresh} />}

      {data && (
        <>
          {/* ── BALANCE SHEET ── */}
          <Card className="print:shadow-none print:border-ps-border-strong">
            <CardHeader className="pb-2">
              <CardTitle className="text-base">
                Balance Sheet as at 31 March {Number(fy.start.split("-")[0]) + 1}
              </CardTitle>
              <p className="text-xs text-ps-label">({act}, Part I)</p>
            </CardHeader>
            <CardContent className="pb-4 p-0">
              {/* One side under the other, as the Schedule prints it: side by side, two columns of amounts leave a caption no room. */}
              {divisionIi ? (
                <DivisionIiBalanceSheet doc={divisionIi} current={thisYearEnd} prior={priorLabel} />
              ) : (
                <div className="divide-y divide-ps-border">
                  {/* Equity & Liabilities */}
                  <div>
                    <div className="px-4 py-3 border-b border-ps-border bg-ps-muted">
                      <p className="text-xs font-bold text-ps-ink uppercase tracking-wider">EQUITY AND LIABILITIES</p>
                    </div>
                    <ColumnHeads current={thisYearEnd}
                                 prior={priorLabel} />
                    {bs?.equityAndLiabilities?.map((sec) => (
                      <SectionTable key={sec.heading} section={sec} showPrior={showPrior} />
                    ))}
                    <GrandTotal label="TOTAL EQUITY AND LIABILITIES"
                                paise={bs?.totalEquityLiab ?? 0}
                                prior={bs?.totalEquityLiabPrior ?? null}
                                showPrior={showPrior} />
                  </div>

                  {/* Assets */}
                  <div>
                    <div className="px-4 py-3 border-b border-ps-border bg-ps-muted">
                      <p className="text-xs font-bold text-ps-ink uppercase tracking-wider">ASSETS</p>
                    </div>
                    <ColumnHeads current={thisYearEnd}
                                 prior={priorLabel} />
                    {bs?.assets?.map((sec) => (
                      <SectionTable key={sec.heading} section={sec} showPrior={showPrior} />
                    ))}
                    <GrandTotal label="TOTAL ASSETS"
                                paise={bs?.totalAssets ?? 0}
                                prior={bs?.totalAssetsPrior ?? null}
                                showPrior={showPrior} />
                  </div>
                </div>
              )}

              {/* Para 5's own exception, stated rather than left as an empty
                  column a reader would take for nil. */}
              {!showPrior && data?.comparatives?.reason && (
                <div className="mx-4 mt-3 px-4 py-2.5 rounded-lg text-2xs bg-ps-bg border border-ps-border text-ps-label flex items-start gap-2">
                  <AlertTriangle size={13} className="text-ps-hint flex-shrink-0 mt-0.5" />
                  <span>
                    <span className="font-medium text-ps-body">No comparative column.</span>{" "}
                    {data.comparatives.reason}
                  </span>
                </div>
              )}

              {/* Balance check indicator */}
              {(bs?.totalAssets ?? 0) > 0 && (
                <div className={`mx-4 mt-3 mb-4 px-4 py-2.5 rounded-lg text-xs flex items-center gap-2 font-medium print:hidden ${isBalanced ? "bg-state-ready-surface text-state-ready" : "bg-state-attention-surface text-state-attention"}`}>
                  {isBalanced
                    ? "Balance Sheet balances — Total Assets = Total Equity & Liabilities"
                    : <><AlertTriangle size={14} /> Balance Sheet does not balance — verify opening entries and retained earnings</>}
                </div>
              )}
            </CardContent>
          </Card>

          {/* ── PROFIT & LOSS ── */}
          <Card className="print:shadow-none print:border-ps-border-strong">
            <CardHeader className="pb-2">
              <CardTitle className="text-base">
                Statement of Profit & Loss for the year ended 31 March {Number(fy.start.split("-")[0]) + 1}
              </CardTitle>
              <p className="text-xs text-ps-label">({act}, Part II)</p>
            </CardHeader>
            <CardContent className="pb-4 p-0">
              {divisionIi ? (
                <DivisionIiProfitAndLoss doc={divisionIi} current={thisYear} prior={priorYear} />
              ) : (
                <>
                  <ColumnHeads current={thisYear} prior={priorYear} />
                  {[...(pl?.revenue ?? []), ...(pl?.expenses ?? [])].map((sec) => (
                    <SectionTable key={sec.heading} section={sec} showPrior={showPrior} />
                  ))}
                  <ProfitSteps showPrior={showPrior} rows={[
                    ...(pl && pl.exceptional !== null && pl.beforeExceptional !== null ? [
                      { label: "Profit before exceptional items and tax (I - II)", paise: pl.beforeExceptional, prior_paise: pl.beforeExceptionalPrior, is_total: true },
                      { label: "Exceptional items", paise: pl.exceptional, prior_paise: pl.exceptionalPrior },
                    ] : []),
                    { label: "Profit before tax", paise: pl?.profitBeforeTax ?? 0, prior_paise: pl?.profitBeforeTaxPrior, is_total: true },
                    { label: "Tax Expense (Current + Deferred)", paise: pl?.taxExpense ?? 0, prior_paise: pl?.taxExpensePrior },
                    { label: "Profit After Tax (PAT)", paise: pl?.profitAfterTax ?? 0, prior_paise: pl?.profitAfterTaxPrior, is_total: true },
                  ]} />
                  {data.earningsPerShare && (
                    <EarningsPerShare key={data.earningsPerShare.financial_year} clientId={clientId} block={data.earningsPerShare} showPrior={showPrior}
                      onSaved={refresh} />
                  )}
                </>
              )}
            </CardContent>
          </Card>

          {divisionIi && <DivisionIiNotes doc={divisionIi} />}

          {/* Statutory note */}
          <p className="text-xs text-ps-hint text-center print:mt-6">
            Prepared as per Schedule III to the Companies Act, 2013. All figures in Indian Rupees (INR).
            This statement is for internal review only — CA sign-off required before filing with MCA/ROC.
          </p>
        </>
      )}
    </div>
  );
}
