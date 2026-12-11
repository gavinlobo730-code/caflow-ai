"use client";

import { useEffect, useState, useCallback, useMemo } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import { RefreshCw, Printer, Download } from "lucide-react";
import { downloadCsv } from "@/components/ui/data-table";
import { toCsv } from "@/lib/table/process";
import { type Column } from "@/lib/table/types";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { api } from "@/lib/api";
import { cachedReport, reportKey } from "@/lib/accounting/reportCache";
import { plBucket, PL_REV_ORDER, PL_EXP_ORDER } from "@/lib/accounting/scheduleIiiCaptions";
import PeriodPicker from "@/components/PeriodPicker";
import { splitPeriodColumns, periodSplitNotice, yearBeforeColumn, type PeriodMode, type LedgerSpan } from "@/lib/dates/periods";
import { readStatementShape, writeStatementShape, type StatementShape } from "@/lib/reports/statementShape";
import { StatementShapePanel, StatementShapeButton } from "@/components/reports/StatementShapePanel";
import { StatementSkeleton } from "@/components/ui/skeleton";
import { toast } from "@/components/ui/use-toast";
import { unreadColumnsSentence } from "@/lib/export/unread";
import { type PLApiLine, type PLApiData } from "@/lib/accounting/statementShapes";
import { NO_FILTER, filterStatementRows, type TrialBalanceFilter } from "@/lib/accounting/trialBalanceFilter";
import { StatementFilterBar } from "@/components/accounting/StatementFilterBar";
import { type AccountBalance, fmt, groupBy } from "@/components/accounting/books/shared";

/** The client's Statement of Profit and Loss. Moved out of the client Accounting page unchanged (the owner's decision of 11-12-2026, IST: a report opens in Reports). */

// ── Profit & Loss ──────────────────────────────────────────────────────────
// All aggregation is server-side (domain.reporting). The component fetches
// account-level lines and groups them per Companies Act 2013, Schedule III,
// Part II for presentation only.

interface PLColumnResult {
  label: string;
  balances: AccountBalance[];
  totals: { revenue: number; expenses: number; net: number };
  // True when this column's backend call failed (error/timeout) rather than
  // genuinely returning zero rows — kept distinct so the UI never renders a
  // failed fetch as "no transactions" (a large-ledger client can otherwise
  // look bookless when the report simply couldn't load).
  error?: boolean;
}

export function ProfitAndLoss({ clientId, financialYear, onFinancialYearChange, onDrillDown, ledgerSpan }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void; onDrillDown: (accountId: string) => void; ledgerSpan: LedgerSpan }) {
  const searchParams = useSearchParams();
  const router = useRouter();
  const basis = (searchParams.get("basis") as "accrual" | "cash") ?? "accrual";

  // Period + "Display columns by" (QuickBooks-style multi-period comparison):
  // pick a window (PeriodPicker), then optionally split it into Monthly/
  // Quarterly/Yearly columns instead of one lump sum. Each column is an
  // independent backend profit_loss() call for its own [start,end] — the
  // frontend only decides which windows to ask for and lays results out
  // side by side (IT Act §44AA; no financial math here).
  // The period, the columns and the year before are the statement's shape, held in its address (POST-A-707) so a shaped
  // statement can be linked, opened in a new tab and saved under "My reports".
  const shape = readStatementShape(searchParams);
  const setShape = (next: StatementShape) =>
    router.replace(`?${writeStatementShape(new URLSearchParams(searchParams.toString()), next).toString()}`, { scroll: false });
  const [shaping, setShaping] = useState(false);
  const periodMode = shape.period;
  const customFrom = shape.from;
  const customTo = shape.to;
  const setPeriodMode = (period: PeriodMode) => setShape({ ...shape, period });
  const setCustomFrom = (from: string) => setShape({ ...shape, from });
  const setCustomTo = (to: string) => setShape({ ...shape, to });
  const yearBefore = useMemo(() => yearBeforeColumn(periodMode, financialYear, { from: customFrom, to: customTo }), [periodMode, financialYear, customFrom, customTo]);
  const comparing = shape.compare && yearBefore !== null;
  const granularity = comparing ? "total" : shape.by;
  // "All Time" means the client's actual posted books, not the 1900-2999
  // placeholder — without this a Monthly/Quarterly split over All Time exceeds
  // the column cap and silently collapses back to a single total. With the year before set beside it, the chosen period is
  // one column and the year before is a second, each the server's own statement for its window.
  const columnDefs = useMemo(
    () => {
      const chosen = splitPeriodColumns(periodMode, financialYear, { from: customFrom, to: customTo }, granularity, undefined, ledgerSpan);
      return comparing && yearBefore ? [...chosen, yearBefore] : chosen;
    },
    [periodMode, financialYear, customFrom, customTo, granularity, ledgerSpan, comparing, yearBefore],
  );
  // The whole window as ONE statement for the server-made file, the way the cash flow's export does (POST-B-171): the columns on
  // screen split it, and the file is the period they add up to.
  const overall = useMemo(
    () => splitPeriodColumns(periodMode, financialYear, { from: customFrom, to: customTo }, "total", undefined, ledgerSpan)[0],
    [periodMode, financialYear, customFrom, customTo, ledgerSpan],
  );
  const splitNotice = useMemo(
    () => periodSplitNotice(periodMode, financialYear, { from: customFrom, to: customTo }, granularity, undefined, ledgerSpan),
    [periodMode, financialYear, customFrom, customTo, granularity, ledgerSpan],
  );

  const [columns, setColumns] = useState<PLColumnResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const updateBasis = (b: "accrual" | "cash") => {
    const params = new URLSearchParams(searchParams.toString());
    params.set("basis", b);
    router.replace(`?${params.toString()}`, { scroll: false });
  };

  const load = useCallback(async (force?: boolean) => {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true);
    try {
      const results = await Promise.all(columnDefs.map(async (col): Promise<PLColumnResult> => {
        try {
          const res = (await cachedReport(
            reportKey([clientId, col.start, col.end, basis, "pl"]),
            () => api.accounting.profitLoss({ basis, start_date: col.start, end_date: col.end, client_id: clientId }),
            { force },
          )) as { success: boolean; data: PLApiData | null };
          // res.success===false only ever comes from a backend error path (see
          // api_response(False, ...) call sites) — a genuinely empty period still
          // returns success=true with empty line arrays. So this branch is always
          // a real failure, never legitimate emptiness; tag it as such.
          if (!res.success || !res.data) return { label: col.label, balances: [], totals: { revenue: 0, expenses: 0, net: 0 }, error: true };
          const d = res.data;
          // Cash-basis lines carry no account_code/account_subtype (the cash
          // engine doesn't classify by Schedule III subtype) — they default
          // to "" / null and fall into that bucket's catch-all below, same
          // shape as accrual otherwise, so both bases share one renderer.
          const toBal = (l: PLApiLine, type: string): AccountBalance => ({
            account_id: l.account_id, account_code: l.account_code ?? "",
            account_name: l.account_name, account_type: type,
            account_subtype: l.account_subtype ?? null,
            schedule_iii_caption: l.schedule_iii_caption ?? null,
            net_paise: l.amount_paise,
          });
          const balances = [
            ...(d.revenue?.lines ?? []).map((l) => toBal(l, "Revenue")),
            ...(d.cost_of_sales?.lines ?? []).map((l) => toBal(l, "Expense")),
            ...(d.operating_expenses?.lines ?? []).map((l) => toBal(l, "Expense")),
          ];
          const expensesTotal = (d.cost_of_sales?.total_paise ?? 0) + (d.operating_expenses?.total_paise ?? 0);
          return {
            label: col.label,
            balances,
            totals: { revenue: d.revenue?.total_paise ?? 0, expenses: expensesTotal, net: d.net_profit_paise ?? 0 },
          };
        } catch {
          // Backend error/timeout for this column — degrade the COLUMN to empty
          // rather than an infinite skeleton (audit M17), but tag it as a failure
          // (not silently-empty) so the UI can show a retry banner instead of
          // rendering a large ledger's report as if it had no transactions.
          return { label: col.label, balances: [], totals: { revenue: 0, expenses: 0, net: 0 }, error: true };
        }
      }));
      setColumns(results);
        setLoaded(true);
    } finally {
      // Each column already degrades to a tagged-failed column of its own, so
      // Promise.all is not expected to reject — but "not expected" is not a
      // guarantee, and a rejection escaping here leaves the report as a
      // skeleton with no way out but a page reload.
      setLoading(false);
    }
  }, [clientId, basis, columnDefs]);

  useEffect(() => { load(); }, [load]);

  // Row identity (account name/subtype for bucket grouping) is the union of
  // every account with activity in ANY column; the VALUE shown for a row
  // always comes from that column's own lookup map — never re-derived
  // across columns, never summed client-side.
  const columnMaps = useMemo(() => columns.map((c) => new Map(c.balances.map((b) => [b.account_id, b.net_paise]))), [columns]);
  const unionAccounts = useMemo(() => {
    const byId = new Map<string, AccountBalance>();
    for (const col of columns) for (const b of col.balances) if (b.net_paise !== 0 && !byId.has(b.account_id)) byId.set(b.account_id, b);
    return Array.from(byId.values());
  }, [columns]);

  const revenue = unionAccounts.filter((b) => b.account_type === "Revenue");
  const expenses = unionAccounts.filter((b) => b.account_type === "Expense");
  // Search by code or name; chooses which account rows are drawn and nothing else (POST-A-136).
  const [filter, setFilter] = useState<TrialBalanceFilter>(NO_FILTER);
  useEffect(() => { setFilter(NO_FILTER); }, [clientId]);
  // Prefer the backend's own Schedule III caption (single source of truth —
  // see PLApiLine above); plBucket() is only a fallback for the brief window
  // where the frontend has redeployed ahead of the backend.
  const captionOf = (b: AccountBalance) => b.schedule_iii_caption ?? plBucket(b.account_type, b.account_subtype);
  const revBuckets = groupBy(revenue, captionOf);
  const expBuckets = groupBy(expenses, captionOf);

  // Defence-in-depth against the exact 2026-07-25 incident: a caption
  // captionOf() produces that ISN'T one of the names above (a mismatch
  // between this file's vocabulary and the backend's pl_bucket(), or a
  // legitimate new category like "Tax Expense" this simpler tab doesn't have
  // a dedicated row for) used to make that whole bucket silently vanish from
  // the statement — the grand total stayed right (summed independently,
  // below) while the line itself just disappeared. Rendering every bucket
  // groupBy() actually produced, not just the ones this list anticipated,
  // means a naming mismatch can no longer hide money from the CA — worst
  // case it shows up out of statutory order under its own heading.
  const revExtraBuckets = Object.keys(revBuckets).filter((k) => !PL_REV_ORDER.includes(k));
  const expExtraBuckets = Object.keys(expBuckets).filter((k) => !PL_EXP_ORDER.includes(k));

  // Grand totals per column are the backend's own authoritative figures —
  // never re-derived from the union above.
  const totalRevenueByCol = columns.map((c) => c.totals.revenue);
  const totalExpensesByCol = columns.map((c) => c.totals.expenses);
  const netByCol = columns.map((c) => c.totals.net);
  // The most recent column's sign drives the Profit/Loss label: the last of a split, the first when the year before is beside it.
  const netPL = (comparing ? netByCol[0] : netByCol[netByCol.length - 1]) ?? 0;

  const BasisToggle = () => (
    <div className="flex rounded border border-ps-border overflow-hidden text-xs">
      <button onClick={() => updateBasis("accrual")} className={`px-3 py-1 font-medium transition-colors ${basis === "accrual" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>Accrual</button>
      <button onClick={() => updateBasis("cash")} className={`px-3 py-1 font-medium border-l border-ps-border transition-colors ${basis === "cash" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>Cash</button>
    </div>
  );

  // CSV export — plain rupee numbers (no ₹ prefix / comma grouping), one
  // column per displayed period.
  const buildPlExportRows = (): Record<string, string>[] => {
    const rows: Record<string, string>[] = [];
    const pushRow = (section: string, particulars: string, values: number[]) => {
      const row: Record<string, string> = { section, particulars };
      columns.forEach((c, i) => { row[c.label] = ((values[i] ?? 0) / 100).toFixed(2); });
      rows.push(row);
    };
    [...PL_REV_ORDER, ...revExtraBuckets].forEach((bucket) => {
      (revBuckets[bucket] ?? []).forEach((item) => pushRow(bucket, item.account_name, columnMaps.map((m) => m.get(item.account_id) ?? 0)));
    });
    pushRow("", "Total Revenue", totalRevenueByCol);
    [...PL_EXP_ORDER, ...expExtraBuckets].forEach((bucket) => {
      (expBuckets[bucket] ?? []).forEach((item) => pushRow(bucket, item.account_name, columnMaps.map((m) => m.get(item.account_id) ?? 0)));
    });
    pushRow("", "Total Expenses", totalExpensesByCol);
    pushRow("", "Net Profit / (Loss)", netByCol);
    return rows;
  };
  const plExportColumns: Column<Record<string, string>>[] = [
    { key: "section", header: "Section", accessor: (r) => r.section },
    { key: "particulars", header: "Particulars", accessor: (r) => r.particulars },
    ...columns.map((c, i): Column<Record<string, string>> => ({ key: `col${i}`, header: `${c.label} (₹)`, accessor: (r) => r[c.label] ?? "" })),
  ];
  const plExportDisabled = !loaded || unionAccounts.length === 0;

  return (
    <div className="max-w-ps-data mx-auto flex flex-col gap-4 lg:flex-row-reverse lg:items-start">
      <StatementShapePanel idPrefix="pl" shape={shape} onChange={setShape} open={shaping} yearBefore={yearBefore} />
      <div className="min-w-0 flex-1 space-y-4">
      {/* The report's name is the heading above it in Reports, so the controls stand alone here. */}
      <div className="flex items-center justify-end flex-wrap gap-2">
        <div className="flex items-center gap-2 flex-wrap print:hidden">
          <StatementShapeButton open={shaping} onToggle={() => setShaping((v) => !v)} shape={shape} yearBefore={yearBefore} />
          <PeriodPicker
            mode={periodMode} onModeChange={setPeriodMode} financialYear={financialYear}
            onFinancialYearChange={onFinancialYearChange}
            customFrom={customFrom} customTo={customTo} onCustomFromChange={setCustomFrom} onCustomToChange={setCustomTo}
            ariaLabel="Period"
          />
          <BasisToggle />
          <button disabled={loading} onClick={() => load(true)} className="disabled:opacity-40 p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label"><RefreshCw size={13} className={loading ? "animate-spin" : ""} /></button>
          {/* The server-made Profit and Loss for the whole period, from the same function the columns call (POST-B-171). */}
          <ReportExportButtons report="profit-loss" clientId={clientId} formats={["pdf", "xlsx"]}
            params={{ start_date: overall.start, end_date: overall.end, basis }} disabled={plExportDisabled || overall.start > overall.end} />
          <button
            onClick={() => {
              // A period whose read failed is refused in words, never written as 0.00 (POST-A-464).
              const refused = unreadColumnsSentence(columns, "profit and loss");
              if (refused) { toast({ title: refused, variant: "destructive" }); return; }
              downloadCsv(`profit-and-loss-${financialYear}.csv`, toCsv(buildPlExportRows(), plExportColumns));
            }}
            disabled={plExportDisabled}
            className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label"
            title="Export CSV"
          >
            <Download size={13} />
          </button>
          <button onClick={() => window.print()} className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label" title="Print"><Printer size={13} /></button>
        </div>
      </div>

      {/* Why a requested column split did not happen. Previously this collapsed
          in silence, so "Display: Quarterly" looked like a broken control. */}
      {splitNotice && (
        <div role="status" className="bg-ps-bg border border-ps-border rounded px-3 py-2 text-xs text-ps-label">
          {splitNotice}
        </div>
      )}

      {/* Cash basis disclaimer — IT Act §44AA */}
      {basis === "cash" && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded px-3 py-2 text-xs text-state-attention">
          Cash basis — management reporting only (IT Act §44AA). Revenue shown only when collected; expenses when paid. GST returns are not affected.
        </div>
      )}

      {loading && <StatementSkeleton sections={2} rowsPerSection={3} />}

      {!loading && loaded && unionAccounts.length > 0 && (
        <StatementFilterBar idPrefix="pl" accounts={unionAccounts} filter={filter} onChange={setFilter} />
      )}

      {!loading && loaded && (
        <div className="bg-white rounded-xl border border-ps-border overflow-x-auto print:border-0 shadow-sm">
          <div className="px-5 py-4 bg-ps-bg border-b border-ps-border print:bg-white">
            <p className="text-xs font-bold text-ps-label uppercase tracking-wide">Statement of Profit & Loss{basis === "cash" ? " (Cash Basis)" : ""}</p>
            <p className="text-3xs text-ps-hint mt-0.5">
              {comparing
                ? `${columns[0]?.label}, with ${columns[1]?.label} beside it`
                : columns.length > 1 ? `${columns.length} periods: ${columns[0]?.label} – ${columns[columns.length - 1]?.label}` : columns[0]?.label}
            </p>
          </div>
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label text-3xs bg-ps-bg">
                <th className="px-5 py-2 text-left font-semibold">Particulars</th>
                {columns.map((c, i) => <th key={i} className="px-4 py-2 text-right font-semibold whitespace-nowrap">{c.label} (₹)</th>)}
              </tr>
            </thead>
            <tbody>
              <tr><td colSpan={columns.length + 1} className="px-5 py-2 font-semibold text-ps-body bg-ps-bg text-3xs uppercase tracking-wide"><div>I. Revenue</div></td></tr>
              {[...PL_REV_ORDER, ...revExtraBuckets].map((bucket) => {
                const items = revBuckets[bucket] ?? [];
                if (items.length === 0) return null;
                return <PLSection key={bucket} label={bucket} items={items} columnMaps={columnMaps} onDrillDown={onDrillDown} filter={filter} />;
              })}
              <tr className="border-t border-ps-border font-semibold">
                <td className="px-5 py-2.5 text-ps-ink">Total Revenue (I)</td>
                {totalRevenueByCol.map((v, i) => <td key={i} className="px-4 py-2.5 text-right font-mono text-ps-ink">{fmt(v)}</td>)}
              </tr>
              <tr><td colSpan={columns.length + 1} className="px-5 py-2 font-semibold text-ps-body bg-ps-bg text-3xs uppercase tracking-wide"><div>II. Expenses</div></td></tr>
              {[...PL_EXP_ORDER, ...expExtraBuckets].map((bucket) => {
                const items = expBuckets[bucket] ?? [];
                if (items.length === 0) return null;
                return <PLSection key={bucket} label={bucket} items={items} columnMaps={columnMaps} onDrillDown={onDrillDown} filter={filter} />;
              })}
              <tr className="border-t border-ps-border font-semibold">
                <td className="px-5 py-2.5 text-ps-ink">Total Expenses (II)</td>
                {totalExpensesByCol.map((v, i) => <td key={i} className="px-4 py-2.5 text-right font-mono text-ps-ink">{fmt(v)}</td>)}
              </tr>
              <tr className="border-t-2 border-ps-border-strong font-bold text-sm bg-ps-bg">
                <td className="px-5 py-3 text-ps-ink">{netPL >= 0 ? "III. Profit for the Period (I − II)" : "III. Loss for the Period (II − I)"}</td>
                {netByCol.map((v, i) => <td key={i} className={`px-4 py-3 text-right font-mono ${v >= 0 ? "text-money-in" : "text-money-negative"}`}>{fmt(Math.abs(v))}</td>)}
              </tr>
            </tbody>
          </table>
          {columns.some((c) => c.error) ? (
            <div className="text-center py-12">
              <p className="text-sm text-state-problem font-medium mb-2">
                Couldn&apos;t load {columns.filter((c) => c.error).length > 1 ? "some periods" : "this report"} — the request failed or timed out.
              </p>
              <button disabled={loading} onClick={() => load(true)} className="disabled:opacity-40 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
            </div>
          ) : unionAccounts.length === 0 && (
            <div className="text-center py-12 text-ps-hint text-sm">No posted entries with Revenue or Expense accounts in the selected period.</div>
          )}
        </div>
      )}
      </div>
    </div>
  );
}

function PLSection({
  label, items, columnMaps, onDrillDown, filter = NO_FILTER,
}: {
  label: string; items: AccountBalance[]; columnMaps: Map<string, number>[]; onDrillDown: (accountId: string) => void; filter?: TrialBalanceFilter;
}) {
  const [open, setOpen] = useState(true);
  // The caption's figure is the sum of ALL its accounts; the filter chooses only which account rows are drawn under it (POST-A-136).
  const totals = columnMaps.map((m) => items.reduce((s, item) => s + (m.get(item.account_id) ?? 0), 0));
  const drawn = filterStatementRows(items, filter);
  return (
    <>
      <tr className="cursor-pointer hover:bg-ps-bg" onClick={() => setOpen((o) => !o)}>
        <td className="px-5 py-2 text-ps-body font-medium pl-8">{label}</td>
        {totals.map((t, i) => <td key={i} className="px-4 py-2 text-right font-mono text-ps-body">{fmt(t)}</td>)}
      </tr>
      {open && drawn.map((item) => (
        <tr key={item.account_id} className="text-ps-hint hover:bg-ps-bg cursor-pointer" onClick={() => onDrillDown(item.account_id)}>
          <td className="px-5 py-1.5 pl-14 hover:text-link hover:underline">{item.account_name}</td>
          {columnMaps.map((m, i) => <td key={i} className="px-4 py-1.5 text-right font-mono hover:text-link hover:underline">{fmt(m.get(item.account_id) ?? 0)}</td>)}
        </tr>
      ))}
    </>
  );
}
