"use client";

import { useEffect, useState, useCallback, useMemo } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import { RefreshCw, CheckCircle, Printer, Download } from "lucide-react";
import { formatPaise } from "@/lib/services/formatting";
import CashFlowSectionBlock from "@/components/accounting/CashFlowSectionBlock";
import { downloadCsv } from "@/components/ui/data-table";
import { toCsv } from "@/lib/table/process";
import { type Column } from "@/lib/table/types";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { api } from "@/lib/api";
import { cachedReport, reportKey } from "@/lib/accounting/reportCache";
import PeriodPicker from "@/components/PeriodPicker";
import { splitPeriodColumns, periodSplitNotice, type PeriodMode, type PeriodColumn, type LedgerSpan } from "@/lib/dates/periods";
import { readStatementShape, writeStatementShape, type StatementShape } from "@/lib/reports/statementShape";
import { StatementShapePanel, StatementShapeButton } from "@/components/reports/StatementShapePanel";
import { cfUnion, cfAmount, aggregateCashFlow, cashFlowTiesOut, mapWithLimit, type CFData, type CFColumn } from "@/lib/accounting/cashFlowMatrix";
import { CF_EXTRA_ROWS, CF_RECON_ROWS, CFMatrix } from "@/components/accounting/CashFlowMatrixTable";
import { StatementSkeleton } from "@/components/ui/skeleton";
import { toast } from "@/components/ui/use-toast";
import { unreadColumnsSentence } from "@/lib/export/unread";

/** The client's Cash Flow Statement (AS-3). Moved out of the client Accounting page unchanged (the owner's decision of 11-12-2026, IST: a report opens in Reports). */

// ── Cash Flow Statement ────────────────────────────────────────────────────
// AS-3 (indirect), Companies Act 2013 Schedule III. ALL classification and
// arithmetic are server-side (domain.reporting); this component only passes the
// period + client_id and renders the authoritative response (CLAUDE.md).

// Types and the multi-period arithmetic live in lib/accounting/cashFlowMatrix —
// summing a balance instead of taking an endpoint is a silent money bug, and it
// belongs somewhere a unit test can reach it.

// Sign-preserving money format (cash flow direction matters — inflow vs outflow).
// The shared formatter already preserves the sign.
function fmtSigned(paise: number): string {
  return formatPaise(paise);
}

export function CashFlow({ clientId, financialYear, onFinancialYearChange, ledgerSpan }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void; ledgerSpan: LedgerSpan }) {
  const [columns, setColumns] = useState<CFColumn[]>([]);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);

  // Period + "Display columns by", the same pair P&L and Balance Sheet carry.
  // This tab used to take only the page-level FY and hardcode fyDateRange() off
  // it, so neither control existed; #281 added the period, and the split needed
  // the matrix layout above before its dropdown could mean anything.
  //
  // Still NO basis toggle. A cash flow statement is actual cash by definition.
  // The accrual stream is requested because the operating RECONCILIATION works
  // backwards from accrual net profit — an implementation detail of that
  // reconciliation, not a basis the user picks.
  //
  // The period and the columns are the statement's shape, held in its address (POST-A-707) so it can be linked and saved
  // under "My reports". No year before beside it: the columns here are one window split, added up as one (the opening
  // cash of the first, the closing cash of the last), so a year set beside them would be added in.
  const searchParams = useSearchParams();
  const router = useRouter();
  const shape = readStatementShape(searchParams);
  const setShape = (next: StatementShape) =>
    router.replace(`?${writeStatementShape(new URLSearchParams(searchParams.toString()), { ...next, compare: false }).toString()}`, { scroll: false });
  const [shaping, setShaping] = useState(false);
  const periodMode = shape.period;
  const customFrom = shape.from;
  const customTo = shape.to;
  const granularity = shape.by;
  const setPeriodMode = (period: PeriodMode) => setShape({ ...shape, period });
  const setCustomFrom = (from: string) => setShape({ ...shape, from });
  const setCustomTo = (to: string) => setShape({ ...shape, to });

  const columnDefs = useMemo(
    () => splitPeriodColumns(periodMode, financialYear, { from: customFrom, to: customTo }, granularity, undefined, ledgerSpan),
    [periodMode, financialYear, customFrom, customTo, granularity, ledgerSpan],
  );
  const splitNotice = useMemo(
    () => periodSplitNotice(periodMode, financialYear, { from: customFrom, to: customTo }, granularity, undefined, ledgerSpan),
    [periodMode, financialYear, customFrom, customTo, granularity, ledgerSpan],
  );
  // The whole window regardless of how it was split — for the heading, the CSV
  // filename and the inverted-range check, none of which are per column.
  const overall = useMemo(
    () => splitPeriodColumns(periodMode, financialYear, { from: customFrom, to: customTo }, "total", undefined, ledgerSpan)[0],
    [periodMode, financialYear, customFrom, customTo, ledgerSpan],
  );
  // A custom range typed end-first. periodSplitNotice only speaks for column
  // splits, so this tab says it itself — silently fetching an impossible range
  // and rendering zeroes would read as "no cash movements".
  const rangeInverted = overall.start > overall.end;

  const fetchColumn = useCallback(async (col: PeriodColumn, force?: boolean): Promise<CFColumn> => {
    try {
      const res = (await cachedReport(
        // The RANGE is in the key, not the financial year. Keyed on the FY,
        // a switch to Last 3 Months served the FY's cached statement back
        // under the new heading — and every monthly column would collide.
        reportKey([clientId, col.start, col.end, "accrual", "cf"]),
        () => api.accounting.cashFlow({ basis: "accrual", start_date: col.start, end_date: col.end, client_id: clientId }),
        { force },
      )) as { success: boolean; data: CFData | null };
      // res.success===false only ever comes from a backend error path.
      if (!res.success || !res.data) return { ...col, data: null, error: true };
      return { ...col, data: res.data, error: false };
    } catch {
      // Degrade this COLUMN, never the statement: one slow month must not
      // blank the other eleven (audit M17).
      return { ...col, data: null, error: true };
    }
  }, [clientId]);

  const load = useCallback(async (force?: boolean) => {
    if (!clientId || clientId === "_placeholder") return;
    if (rangeInverted) { setColumns([]); setLoaded(true); return; }
    setLoading(true);
    try {
      // Scoped to THIS client (each client is a separate entity — never
      // aggregated across the firm). All figures come from the backend AS-3
      // engine; one call per column, each cached on its own range.
      //
      // TWO AT A TIME, not Promise.all. This is the slowest endpoint in the
      // product — lib/api's request() records it at 53-57s for a 12,836-entry
      // ledger against a 45s abort that is deliberately not retried — and
      // twelve monthly columns fired together put twelve copies of it on one
      // free-tier instance. Two of four quarterly columns timing out is exactly
      // what that looks like, and the journal bulk action a few hundred lines
      // up already carries the same warning.
      setColumns(await mapWithLimit(columnDefs, 2, (col) => fetchColumn(col, force)));
    } finally {
      setLoading(false); setLoaded(true);
    }
  }, [clientId, columnDefs, rangeInverted, fetchColumn]);

  /** Re-fetch only the periods that failed, leaving the ones that loaded alone.
   *  Reloading everything to recover two columns would re-run the queries that
   *  already succeeded — the exact load that made these two miss the budget. */
  const retryFailed = useCallback(async () => {
    const failed = columns.filter((c) => c.error);
    if (!failed.length) return;
    setLoading(true);
    try {
      const fixed = await mapWithLimit(failed, 2, (col) => fetchColumn(col, true));
      const byLabel = new Map(fixed.map((c) => [c.label, c]));
      setColumns((prev) => prev.map((c) => byLabel.get(c.label) ?? c));
    } finally {
      setLoading(false);
    }
  }, [columns, fetchColumn]);

  useEffect(() => { load(); }, [load]);

  const withData = useMemo(() => columns.filter((c) => c.data), [columns]);
  const allFailed = loaded && columns.length > 0 && withData.length === 0;

  // aggregateCashFlow, not an inline reduce: opening and closing are endpoints
  // of the window, not sums across it, and getting that wrong counts the cash
  // on hand once per column. lib/accounting/cashFlowMatrix.test.ts pins it.
  const agg = useMemo(() => aggregateCashFlow(columns), [columns]);

  const single = columns.length === 1 ? columns[0].data : null;
  const r = single?.operating_reconciliation;

  // CSV export — plain rupee numbers (no ₹ prefix / comma grouping) so the
  // amount columns are directly usable as spreadsheet numbers. One column per
  // displayed period, matching the screen.
  const buildCfExportRows = (): Record<string, string>[] => {
    const rows: Record<string, string>[] = [];
    const push = (section: string, particulars: string, valueOf: (c: CFColumn) => number) => {
      const row: Record<string, string> = { section, particulars };
      columns.forEach((c) => { row[c.label] = (valueOf(c) / 100).toFixed(2); });
      rows.push(row);
    };
    ([
      { label: "Operating Activities", pick: (d: CFData) => d.operating },
      { label: "Investing Activities", pick: (d: CFData) => d.investing },
      { label: "Financing Activities", pick: (d: CFData) => d.financing },
    ]).forEach(({ label, pick }) => {
      cfUnion(columns, pick).forEach((a) => push(label, a.name, (c) => cfAmount(c.data, pick, a.id)));
      push(label, "Net Cash", (c) => (c.data ? pick(c.data).total_paise : 0));
      if (label === "Operating Activities" && columns.some((c) => c.data && CF_EXTRA_ROWS.tax.of(c.data) !== 0)) {
        push(label, CF_EXTRA_ROWS.tax.label, (c) => (c.data ? CF_EXTRA_ROWS.tax.of(c.data) : 0));
      }
    });
    if (agg?.exchange) push("", CF_EXTRA_ROWS.exchange.label, (c) => (c.data ? CF_EXTRA_ROWS.exchange.of(c.data) : 0));
    push("", "Opening Cash", (c) => c.data?.opening_cash_paise ?? 0);
    push("", "Net Change", (c) => c.data?.net_change_paise ?? 0);
    push("", "Closing Cash", (c) => c.data?.closing_cash_paise ?? 0);
    return rows;
  };
  const cfExportColumns: Column<Record<string, string>>[] = [
    { key: "section", header: "Section", accessor: (row) => row.section },
    { key: "particulars", header: "Particulars", accessor: (row) => row.particulars },
    ...columns.map((c, i): Column<Record<string, string>> => ({
      key: `col${i}`, header: `${c.label} (₹)`, accessor: (row) => row[c.label] ?? "",
    })),
  ];

  return (
    <div className="mx-auto max-w-ps-data flex flex-col gap-4 lg:flex-row-reverse lg:items-start">
      <StatementShapePanel idPrefix="cf" shape={shape} onChange={setShape} open={shaping} yearBefore={null} canCompare={false} />
      <div className="min-w-0 flex-1 space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <p className="text-xs font-semibold text-ps-body">Cash Flow Statement — {overall.label}</p>
        <div className="flex items-center gap-2 flex-wrap print:hidden">
          <StatementShapeButton open={shaping} onToggle={() => setShaping((v) => !v)} shape={shape} yearBefore={null} canCompare={false} />
          <PeriodPicker
            mode={periodMode} onModeChange={setPeriodMode} financialYear={financialYear}
            onFinancialYearChange={onFinancialYearChange}
            customFrom={customFrom} customTo={customTo}
            onCustomFromChange={setCustomFrom} onCustomToChange={setCustomTo}
            ariaLabel="Period"
          />
          <button aria-label="Load the cash flow statement again" disabled={loading} onClick={() => load(true)} className="disabled:opacity-40 p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label"><RefreshCw size={13} className={loading ? "animate-spin" : ""} /></button>
          <button
            onClick={() => {
              // A period whose read failed is refused in words, never written as 0.00 (POST-A-464).
              const refused = unreadColumnsSentence(columns, "cash flow");
              if (refused) { toast({ title: refused, variant: "destructive" }); return; }
              downloadCsv(`cash-flow-${overall.start}-to-${overall.end}.csv`, toCsv(buildCfExportRows(), cfExportColumns));
            }}
            disabled={!withData.length}
            className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label"
            title="Export CSV"
          >
            <Download size={13} />
          </button>
          {/* The whole window as ONE statement, from the same cash_flow_statement
              call each column makes (accounting-16). A quarterly split on screen is
              four columns of it; the file is the year they add up to. */}
          <ReportExportButtons report="cash-flow" clientId={clientId} formats={["pdf", "xlsx"]}
            params={{ start_date: overall.start, end_date: overall.end }}
            disabled={rangeInverted || !withData.length} />
          <button onClick={() => window.print()} className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label" title="Print"><Printer size={13} /></button>
        </div>
      </div>

      {rangeInverted && (
        <div role="status" className="bg-ps-bg border border-ps-border rounded px-3 py-2 text-xs text-ps-label">
          That date range ends before it starts.
        </div>
      )}

      {/* Why a requested column split did not happen — as on P&L. Collapsing in
          silence reads as a broken control rather than a deliberate limit. */}
      {splitNotice && (
        <div role="status" className="bg-ps-bg border border-ps-border rounded px-3 py-2 text-xs text-ps-label">
          {splitNotice}
        </div>
      )}

      {loading && <StatementSkeleton sections={3} rowsPerSection={2} />}

      {!loading && allFailed && (
        <div className="text-center py-12">
          <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load the cash flow statement — the request failed or timed out.</p>
          <button disabled={loading} onClick={() => load(true)} className="disabled:opacity-40 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      )}

      {!loading && loaded && !rangeInverted && columns.length > 0 && !allFailed && !withData.length && (
        <div className="text-center py-12 text-ps-hint text-sm">No posted journal entries for {overall.label}.</div>
      )}

      {!loading && agg && (
        <>
          {!agg.complete && (
            <div className="bg-state-attention-surface border border-state-attention-border rounded px-3 py-2 text-xs text-state-attention flex items-center justify-between gap-3 flex-wrap">
              <span>
                {columns.length - withData.length} of {columns.length} periods failed to load. The totals below cover only the periods that did — Opening + Net Change will not tie to Closing.
              </span>
              <button
                onClick={retryFailed}
                disabled={loading}
                className="shrink-0 text-xs px-2.5 py-1 border border-state-attention-border rounded-lg hover:bg-state-attention-hover text-state-attention disabled:opacity-50"
              >
                Retry {columns.length - withData.length} period{columns.length - withData.length === 1 ? "" : "s"}
              </button>
            </div>
          )}
          {/* Two DIFFERENT checks, worded apart (apex-accounting-reports-03):
              the operating-activities reconciliation (net profit + depreciation
              ± working capital tying to the operating cash actually posted) and
              the opening/closing cash-balance tie-out are independent, and a
              banner that only ever named the second was the wrong diagnosis for
              a failure of the first — with no figure anywhere to show a CA
              where the difference went. */}
          {!agg.reconciles && (
            <div className="bg-state-attention-surface border border-state-attention-border rounded px-3 py-2 text-xs text-state-attention">
              {!agg.opReconciles ? (
                <>
                  The operating-activities reconciliation does not tie out for this period — net profit, depreciation, working-capital movements and what moved without cash do not add up to the operating cash actually posted.{" "}
                  <span className="font-semibold">Unreconciled difference: {fmtSigned(agg.opReconciliationDiffPaise)}.</span>{" "}
                  Please review the ledger.
                </>
              ) : !cashFlowTiesOut(agg) ? (
                <>Cash flow does not reconcile to the change in cash balances for this period. Please review the ledger.</>
              ) : (
                <>Cash flow does not reconcile for this period. Please review the ledger.</>
              )}
            </div>
          )}

          {/* Summary strip — the whole window, however it is split below. Two across while the shaping panel takes the
              width beside it, so a figure is never broken after its minus sign. */}
          <div className={`grid grid-cols-2 gap-3 ${shaping ? "" : "lg:grid-cols-4"}`}>
            {[
              { label: "Operating", paise: agg.operating },
              { label: "Investing", paise: agg.investing },
              { label: "Financing", paise: agg.financing },
              { label: "Net Change", paise: agg.netChange },
            ].map((s) => (
              <div key={s.label} className="rounded-xl border border-ps-border bg-white p-3 text-center shadow-sm">
                <p className="text-3xs font-medium text-ps-label mb-1">{s.label}</p>
                <p className={`text-sm font-bold tabular-nums ${s.paise >= 0 ? "text-money-in" : "text-money-out"}`}>{fmtSigned(s.paise)}</p>
              </div>
            ))}
          </div>

          {/* Opening → Closing */}
          <div className="bg-white rounded-xl border border-ps-border p-4 flex items-center gap-4 flex-wrap shadow-sm">
            <div>
              <p className="text-3xs text-ps-hint">Opening Cash</p>
              <p className="text-sm font-semibold text-ps-ink">{fmtSigned(agg.opening)}</p>
            </div>
            <span className="text-ps-hint font-medium">+</span>
            <div>
              <p className="text-3xs text-ps-hint">Net Change</p>
              <p className={`text-sm font-semibold ${agg.netChange >= 0 ? "text-money-in" : "text-money-out"}`}>{fmtSigned(agg.netChange)}</p>
            </div>
            <span className="text-ps-hint font-medium">=</span>
            <div>
              <p className="text-3xs text-ps-hint">Closing Cash</p>
              <p className="text-sm font-semibold text-ps-ink">{fmtSigned(agg.closing)}</p>
            </div>
            {agg.reconciles && agg.complete && <CheckCircle size={16} className="text-state-ready ml-auto shrink-0" />}
          </div>

          {single ? (
            <>
              <CashFlowSectionBlock title="A. Cash from Operating Activities" section={single.operating}
                ofWhich={{ label: CF_EXTRA_ROWS.tax.label, paise: CF_EXTRA_ROWS.tax.of(single) }} />
              <CashFlowSectionBlock title="B. Cash from Investing Activities" section={single.investing} />
              <CashFlowSectionBlock title="C. Cash from Financing Activities" section={single.financing} />
              {agg.exchange !== 0 && (
                <div className="bg-white rounded-xl border border-ps-border px-5 py-3 flex items-center justify-between gap-3 text-xs shadow-sm">
                  <span className="text-ps-body">{CF_EXTRA_ROWS.exchange.label}</span>
                  <span className={`font-mono font-medium whitespace-nowrap ${agg.exchange > 0 ? "text-money-in" : "text-money-out"}`}>{fmtSigned(agg.exchange)}</span>
                </div>
              )}

              {/* Operating reconciliation (indirect method) */}
              {r && (
                <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
                  <div className="px-5 py-3 border-b border-ps-border bg-ps-bg">
                    <h3 className="text-xs font-semibold text-ps-body">Operating Reconciliation — Indirect Method</h3>
                  </div>
                  <table className="w-full text-xs">
                    <tbody className="divide-y divide-ps-border">
                      {CF_RECON_ROWS.map(({ label, of }) => {
                        const paise = of(r);
                        return paise !== 0 ? (
                          <tr key={label} className="hover:bg-ps-bg">
                            <td className="px-5 py-2 pl-8 text-ps-body">{label}</td>
                            <td className={`px-5 py-2 text-right font-mono font-medium max-lg:whitespace-nowrap ${paise >= 0 ? "text-money-in" : "text-money-out"}`}>{fmtSigned(paise)}</td>
                          </tr>
                        ) : null;
                      })}
                    </tbody>
                    <tfoot>
                      <tr className="border-t border-ps-border bg-ps-bg">
                        <td className="px-5 py-2 text-xs font-semibold text-ps-body">Net Cash from Operations</td>
                        <td className={`px-5 py-2 text-right font-mono text-sm font-bold max-lg:whitespace-nowrap ${r.net_cash_operating_paise >= 0 ? "text-money-in" : "text-money-out"}`}>{fmtSigned(r.net_cash_operating_paise)}</td>
                      </tr>
                    </tfoot>
                  </table>
                </div>
              )}
            </>
          ) : (
            <CFMatrix columns={columns} />
          )}

          {!!withData[0]?.data?.how_sorted?.length && (
            <div className="text-xs text-ps-label space-y-1.5">
              <p className="font-semibold text-ps-body">How this statement sorts cash</p>
              <ul className="list-disc pl-5 space-y-1">
                {withData[0].data.how_sorted.map((sentence) => <li key={sentence}>{sentence}</li>)}
              </ul>
            </div>
          )}

          <p className="text-3xs text-ps-hint text-center">
            AS-3 (Accounting Standard on Cash Flow Statements) · Companies Act 2013 Schedule III · Indirect Method
          </p>
        </>
      )}
      </div>
    </div>
  );
}
