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
import { Printer, AlertTriangle, Download } from "lucide-react";
// xlsx is fetched by the export click below and is NOT imported here: a static
// `import * as XLSX from "xlsx"` put SheetJS (135 KB gzip) in this page's first
// load for a button most visits never press. Namespace object, never `.default`
// (scripts/a-dynamic-xlsx-import-has-no-default.test.ts); the rule that no file
// imports it statically is scripts/the-spreadsheet-library-is-not-in-the-first-load.test.ts.
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StatementSkeleton, LoadingRegion } from "@/components/ui/skeleton";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { formatPaise } from "@/lib/services/formatting";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { CLIENT_LIST_UNREAD } from "@/lib/clients/clientListUnread";
import { getFirmId } from "@/lib/data/getFirmId";
import { api } from "@/lib/api";
import { currentFinancialYearLabel } from "@/lib/dateMath";
import { Callout } from "@/components/ui/callout";
import { buildWorkbook, moneyCell } from "@/lib/export/xlsx";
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

interface LineItem {
  label: string;
  paise: number;
  indent?: boolean;
  /** The corresponding amount for the immediately preceding reporting period.
   *  Schedule III General Instructions para 5 makes this mandatory for ALL
   *  items including notes; it is null only where there is no preceding period,
   *  which is para 5's own exception for a company's first statements. */
  prior_paise?: number | null;
}

interface ScheduleSection {
  heading: string;
  lines: LineItem[];
  total_paise: number;
  totalLabel?: string;
  prior_total_paise?: number | null;
}

/** Whether this document has a comparative column at all, and why not. */
interface Comparatives {
  present: boolean;
  period: { fy_start: string | null; fy_end: string | null } | null;
  reason: string | null;
}

// ─── Data fetching ────────────────────────────────────────────────────────────


interface ScheduleData {
  balanceSheet: {
    equityAndLiabilities: ScheduleSection[];
    assets: ScheduleSection[];
    totalEquityLiab: number;
    totalAssets: number;
    isBalanced: boolean;
    totalEquityLiabPrior: number | null;
    totalAssetsPrior: number | null;
  };
  profitAndLoss: {
    revenue: ScheduleSection[];
    expenses: ScheduleSection[];
    totalRevenue: number;
    totalExpenses: number;
    profitBeforeTax: number;
    taxExpense: number;
    profitAfterTax: number;
    totalRevenuePrior: number | null;
    totalExpensesPrior: number | null;
    profitBeforeTaxPrior: number | null;
    taxExpensePrior: number | null;
    profitAfterTaxPrior: number | null;
  };
  comparatives: Comparatives;
}

// Backend Schedule III response (domain.reporting.schedule_iii). Amounts are
// authoritative, accrual, and already grouped into the statutory captions
// server-side (Companies Act 2013, Schedule III). The UI only renders.
interface ApiSection {
  heading: string; lines: LineItem[]; total_paise: number; total_label?: string;
  prior_total_paise?: number | null;
}
interface ScheduleApiData {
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
    profit_before_tax_paise: number;
    tax_expense_paise: number;
    profit_after_tax_paise: number;
    total_revenue_prior_paise?: number | null;
    total_expenses_prior_paise?: number | null;
    profit_before_tax_prior_paise?: number | null;
    tax_expense_prior_paise?: number | null;
    profit_after_tax_prior_paise?: number | null;
  };
  comparatives: Comparatives;
}

const toSection = (s: ApiSection): ScheduleSection => ({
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
  };
}

// ─── UI components ────────────────────────────────────────────────────────────

/** Schedule III presents amounts in brackets when negative, and an em dash for
 *  nil. A missing COMPARATIVE is different from a nil one and renders blank —
 *  see the comparatives banner for why. */
function amount(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "";
  if (paise === 0) return "—";
  return paise < 0 ? `(${formatPaise(Math.abs(paise))})` : formatPaise(paise);
}

/**
 * One statutory section, with the preceding period's corresponding amounts
 * beside it.
 *
 * Schedule III General Instructions para 5: "the corresponding amounts
 * (comparatives) for the immediately preceding reporting period for ALL items
 * shown in the Financial Statements including notes shall also be given." A
 * one-column balance sheet is not a Schedule III balance sheet, so the second
 * column is not optional styling — it is the disclosure.
 *
 * `showPrior` comes from the document, not from whether a number happens to be
 * present: with no preceding period there is no column at all, rather than a
 * column of blanks a reader would take for nil.
 */
function SectionTable({ section, showPrior }: { section: ScheduleSection; showPrior: boolean }) {
  return (
    <div className="mb-4">
      <div className="bg-ps-bg px-4 py-2 border-b border-ps-border">
        <p className="text-xs font-semibold text-ps-body uppercase tracking-wide">{section.heading}</p>
      </div>
      {section.lines.map((line) => (
        <div key={line.label} className="flex items-baseline px-4 py-2 border-b border-ps-border last:border-b-0">
          <span className={`text-sm text-ps-body flex-1 ${line.indent ? "pl-4" : ""}`}>{line.label}</span>
          <span className="text-sm tabular-nums text-ps-ink font-medium w-36 text-right">
            {amount(line.paise)}
          </span>
          {showPrior && (
            <span className="text-sm tabular-nums text-ps-label w-36 text-right">
              {amount(line.prior_paise)}
            </span>
          )}
        </div>
      ))}
      <div className="flex items-baseline px-4 py-2.5 bg-brand-surface font-semibold">
        <span className="text-sm text-brand-dark flex-1">{section.totalLabel ?? `Total`}</span>
        <span className="text-sm tabular-nums text-brand w-36 text-right">
          {formatPaise(section.total_paise)}
        </span>
        {showPrior && (
          <span className="text-sm tabular-nums text-ps-label w-36 text-right">
            {amount(section.prior_total_paise)}
          </span>
        )}
      </div>
    </div>
  );
}

/** The column heads. Without them the second column is an unlabelled number. */
function ColumnHeads({ current, prior }: { current: string; prior: string | null }) {
  return (
    <div className="flex items-baseline px-4 py-1.5 border-b border-ps-border bg-white">
      <span className="flex-1" />
      <span className="text-3xs uppercase tracking-wide text-ps-label w-36 text-right">{current}</span>
      {prior && (
        <span className="text-3xs uppercase tracking-wide text-ps-hint w-36 text-right">{prior}</span>
      )}
    </div>
  );
}

/** A grand total row, in the same two-column grid as everything above it. */
function GrandTotal({ label, paise, prior, showPrior }: {
  label: string; paise: number; prior: number | null; showPrior: boolean;
}) {
  return (
    <div className="flex items-baseline px-4 py-3 bg-brand text-white font-bold">
      <span className="text-sm flex-1">{label}</span>
      <span className="text-sm tabular-nums w-36 text-right">{formatPaise(paise)}</span>
      {showPrior && (
        <span className="text-sm tabular-nums text-brand-light w-36 text-right">{amount(prior)}</span>
      )}
    </div>
  );
}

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

  const pl = data?.profitAndLoss;
  const bs = data?.balanceSheet;
  const isBalanced = bs?.isBalanced ?? false;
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
        <button
          onClick={async () => {
            if (!data) return;
            let XLSX: typeof import("xlsx");
            try {
              XLSX = await import("xlsx");
            } catch {
              setError("Could not load the Excel writer. Check your connection and try again.");
              return;
            }
            // The export carries the comparative column too. A workbook a CA
            // hands to an auditor with one column is the same defect as a
            // one-column statement on screen — Schedule III General
            // Instructions para 5 applies to what is exported, not to what is
            // displayed.
            const priorHead = data.comparatives.present && data.comparatives.period?.fy_end
              ? `Prior (FY ending ${data.comparatives.period.fy_end.slice(0, 4)})`
              : null;
            // A heading row passes `undefined` and carries no figure; a line
            // whose value is genuinely absent passes `null`. Both write an
            // EMPTY cell rather than a zero — a statement with a phantom nil
            // on every heading does not foot by eye.
            const row = (section: string, item: string, paise?: number | null,
                         prior?: number | null): Record<string, string | number | null> => {
              const r: Record<string, string | number | null> = {
                Section: section, Item: item,
                Amount: paise === undefined ? "" : moneyCell(paise),
              };
              if (priorHead) r[priorHead] = prior === undefined ? "" : moneyCell(prior);
              return r;
            };
            const rows: Record<string, string | number | null>[] = [];
            rows.push(row("BALANCE SHEET", ""));
            for (const sec of data.balanceSheet.equityAndLiabilities) {
              rows.push(row(sec.heading, ""));
              for (const l of sec.lines) rows.push(row("", l.label, l.paise, l.prior_paise));
              rows.push(row("", sec.totalLabel ?? "Total", sec.total_paise, sec.prior_total_paise));
            }
            rows.push(row("ASSETS", ""));
            for (const sec of data.balanceSheet.assets) {
              rows.push(row(sec.heading, ""));
              for (const l of sec.lines) rows.push(row("", l.label, l.paise, l.prior_paise));
              rows.push(row("", sec.totalLabel ?? "Total", sec.total_paise, sec.prior_total_paise));
            }
            rows.push(row("PROFIT & LOSS", ""));
            for (const sec of [...data.profitAndLoss.revenue, ...data.profitAndLoss.expenses]) {
              rows.push(row(sec.heading, ""));
              for (const l of sec.lines) rows.push(row("", l.label, l.paise, l.prior_paise));
              rows.push(row("", sec.totalLabel ?? "Total", sec.total_paise, sec.prior_total_paise));
            }
            rows.push(row("Summary", "Profit Before Tax",
                          data.profitAndLoss.profitBeforeTax, data.profitAndLoss.profitBeforeTaxPrior));
            rows.push(row("Summary", "Tax Expense",
                          data.profitAndLoss.taxExpense, data.profitAndLoss.taxExpensePrior));
            rows.push(row("Summary", "Profit After Tax",
                          data.profitAndLoss.profitAfterTax, data.profitAndLoss.profitAfterTaxPrior));
            const wb = buildWorkbook(XLSX, {
              rows,
              moneyColumns: priorHead ? ["Amount", priorHead] : ["Amount"],
              sheetName: "Schedule III",
            });
            XLSX.writeFile(wb, `schedule_iii_${fy.label}.xlsx`);
          }}
          disabled={!data}
          className="flex items-center gap-2 px-4 py-1.5 text-sm border border-ps-border text-ps-body rounded-md hover:bg-ps-bg transition-colors disabled:opacity-40"
        >
          <Download size={15} /> Export Excel
        </button>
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

      {data && (
        <>
          {/* ── BALANCE SHEET ── */}
          <Card className="print:shadow-none print:border-ps-border-strong">
            <CardHeader className="pb-2">
              <CardTitle className="text-base">
                Balance Sheet as at 31 March {Number(fy.start.split("-")[0]) + 1}
              </CardTitle>
              <p className="text-xs text-ps-label">(Companies Act 2013, Schedule III, Part I)</p>
            </CardHeader>
            <CardContent className="pb-4 p-0">
              <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-ps-border">
                {/* Equity & Liabilities */}
                <div>
                  <div className="px-4 py-3 border-b border-ps-border bg-ps-muted">
                    <p className="text-xs font-bold text-ps-ink uppercase tracking-wider">EQUITY AND LIABILITIES</p>
                  </div>
                  <ColumnHeads current={`As at 31 Mar ${Number(fy.start.split("-")[0]) + 1}`}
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
                  <ColumnHeads current={`As at 31 Mar ${Number(fy.start.split("-")[0]) + 1}`}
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
              <p className="text-xs text-ps-label">(Companies Act 2013, Schedule III, Part II)</p>
            </CardHeader>
            <CardContent className="pb-4 p-0">
              <ColumnHeads
                current={`Year ended 31 Mar ${Number(fy.start.split("-")[0]) + 1}`}
                prior={showPrior && data?.comparatives?.period?.fy_end
                  ? `Year ended 31 Mar ${data.comparatives.period.fy_end.slice(0, 4)}`
                  : null} />
              {/* Revenue */}
              {pl?.revenue?.map((sec) => (
                <SectionTable key={sec.heading} section={sec} showPrior={showPrior} />
              ))}

              {/* Expenses */}
              {pl?.expenses?.map((sec) => (
                <SectionTable key={sec.heading} section={sec} showPrior={showPrior} />
              ))}

              {/* Profit summary */}
              <div className="mx-4 mb-4 mt-2 border border-ps-border rounded-lg overflow-hidden">
                <div className="flex items-baseline px-4 py-2.5 bg-ps-bg border-b border-ps-border">
                  <span className="text-sm font-semibold text-ps-ink flex-1">Profit Before Tax (I - II)</span>
                  <span className={`text-sm tabular-nums font-bold w-36 text-right ${(pl?.profitBeforeTax ?? 0) >= 0 ? "text-money-in" : "text-money-negative"}`}>
                    {amount(pl?.profitBeforeTax ?? 0)}
                  </span>
                  {showPrior && (
                    <span className="text-sm tabular-nums text-ps-label w-36 text-right">
                      {amount(pl?.profitBeforeTaxPrior)}
                    </span>
                  )}
                </div>
                <div className="flex items-baseline px-4 py-2.5 border-b border-ps-border">
                  <span className="text-sm text-ps-body pl-4 flex-1">Tax Expense (Current + Deferred)</span>
                  <span className="text-sm tabular-nums text-ps-ink w-36 text-right">{amount(pl?.taxExpense ?? 0)}</span>
                  {showPrior && (
                    <span className="text-sm tabular-nums text-ps-label w-36 text-right">
                      {amount(pl?.taxExpensePrior)}
                    </span>
                  )}
                </div>
                <GrandTotal label="Profit After Tax (PAT)"
                            paise={pl?.profitAfterTax ?? 0}
                            prior={pl?.profitAfterTaxPrior ?? null}
                            showPrior={showPrior} />
              </div>
            </CardContent>
          </Card>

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
