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
import { bsBucket, BS_ASSET_ORDER, BS_LIAB_ORDER, BS_EQ_ORDER } from "@/lib/accounting/scheduleIiiCaptions";
import PeriodPicker from "@/components/PeriodPicker";
import { splitPeriodColumns, periodSplitNotice, yearBeforeColumn, type PeriodMode, type LedgerSpan } from "@/lib/dates/periods";
import { readStatementShape, writeStatementShape, type StatementShape } from "@/lib/reports/statementShape";
import { StatementShapePanel, StatementShapeButton } from "@/components/reports/StatementShapePanel";
import { StatementSkeleton } from "@/components/ui/skeleton";
import { toast } from "@/components/ui/use-toast";
import { unreadColumnsSentence } from "@/lib/export/unread";
import { type BSApiSection, type BSApiData } from "@/lib/accounting/statementShapes";
import { EmptyState } from "@/components/ui/states";
import { NO_FILTER, filterStatementRows, type TrialBalanceFilter } from "@/lib/accounting/trialBalanceFilter";
import { StatementFilterBar } from "@/components/accounting/StatementFilterBar";
import { type AccountBalance, fmt, isDrillableAccount, groupBy } from "@/components/accounting/books/shared";

/** The client's Balance Sheet. Moved out of the client Accounting page unchanged (the owner's decision of 11-12-2026, IST: a report opens in Reports). */

// ── Balance Sheet ──────────────────────────────────────────────────────────
// Cumulative balances up to FY end date.
// Companies Act 2013, Schedule III, Part I.

interface BSColumnResult {
  label: string;
  balances: AccountBalance[];
  totals: { assets: number; liab: number; equity: number; liabEquity: number; balanced: boolean };
  /** The server's readings for this column (POST-A-726 point (11)), drawn once under the statement. */
  readings?: NonNullable<BSApiData["readings"]>;
  // See PLColumnResult.error — a failed fetch must never render as "no data".
  error?: boolean;
}

export function BalanceSheet({ clientId, financialYear, onFinancialYearChange, onDrillDown, ledgerSpan }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void; onDrillDown: (accountId: string) => void; ledgerSpan: LedgerSpan }) {
  const searchParams = useSearchParams();
  const router = useRouter();
  const basis = (searchParams.get("basis") as "accrual" | "cash") ?? "accrual";

  // Period + "Display columns by" — see ProfitAndLoss for the shared design.
  // A Balance Sheet is a point-in-time snapshot, so each column fetches "as
  // of" its own END date rather than a flow over [start,end].
  // The period, the columns and the year before are the statement's shape, held in its address (POST-A-707); see
  // ProfitAndLoss. The year before beside it is the balance as at the same day a year earlier, which is the corresponding
  // figure Schedule III asks a balance sheet to give.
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
  // the column cap and silently collapses back to a single total.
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

  const [columns, setColumns] = useState<BSColumnResult[]>([]);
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
      const results = await Promise.all(columnDefs.map(async (col): Promise<BSColumnResult> => {
        try {
          const res = (await cachedReport(
            reportKey([clientId, col.end, basis, "bs"]),
            () => api.accounting.balanceSheet({ basis, as_of_date: col.end, client_id: clientId }),
            { force },
          )) as { success: boolean; data: BSApiData | null };
          // See ProfitAndLoss.load — res.success===false is always a real backend
          // failure, never legitimate emptiness.
          if (!res.success || !res.data) return { label: col.label, balances: [], totals: { assets: 0, liab: 0, equity: 0, liabEquity: 0, balanced: true }, error: true };
          const d = res.data;
          const fromSection = (secs: BSApiSection[] | undefined, type: string): AccountBalance[] =>
            (secs ?? []).flatMap((s) => (s.lines ?? []).map((l) => ({
              account_id: l.account_id ?? l.account_name, account_code: l.account_code ?? "",
              account_name: l.account_name, account_type: type,
              account_subtype: l.account_subtype ?? null,
              // CARRIED, not recomputed. This line used to stop at
              // account_subtype, so the backend's caption was fetched and
              // discarded and bsBucket() guessed one from the subtype — which
              // cannot see schedule_iii_mapping at all. Measured against
              // production on 11-09-2026: 13 of the 26 mapped balance-sheet
              // accounts were shown under a DIFFERENT caption here than in the
              // year-end statements. Long-term Investments appeared as Other
              // Current Assets (a non-current asset presented as current), a
              // Short-term Borrowing as Other Current Liabilities, and five
              // tax accounts the CA had mapped to Other Current Liabilities
              // appeared under "Tax Liabilities" — a caption the engine does
              // not have and no other statement shows.
              schedule_iii_caption: l.schedule_iii_caption ?? null,
              net_paise: l.balance_paise,
            })));
          const balances = [
            ...fromSection(d.assets, "Asset"),
            ...fromSection(d.liabilities, "Liability"),
            ...fromSection(d.equity, "Equity"),
          ];
          return {
            label: col.label,
            balances,
            totals: {
              assets: d.total_assets_paise ?? 0,
              liab: d.liabilities?.[0]?.total_paise ?? 0,
              equity: d.equity?.[0]?.total_paise ?? 0,
              liabEquity: d.total_liabilities_equity_paise ?? 0,
              balanced: d.is_balanced ?? false,
            },
            readings: Array.isArray(d.readings) ? d.readings : [],
          };
        } catch {
          // Backend error/timeout for this column — degrade the COLUMN to empty
          // (audit M17), tagged as a failure so the UI never renders it as a
          // bookless client.
          return { label: col.label, balances: [], totals: { assets: 0, liab: 0, equity: 0, liabEquity: 0, balanced: true }, error: true };
        }
      }));
      setColumns(results);
        setLoaded(true);
    } finally {
      // Same as ProfitAndLoss.load above.
      setLoading(false);
    }
  }, [clientId, basis, columnDefs]);

  useEffect(() => { load(); }, [load]);

  const columnMaps = useMemo(() => columns.map((c) => new Map(c.balances.map((b) => [b.account_id, b.net_paise]))), [columns]);
  // Row identity is the union across columns. Equity rows are always kept
  // even at a zero balance (Share Capital/Reserves should still appear for
  // a new company) — Asset/Liability rows only appear where at least one
  // column has a nonzero balance, mirroring the original single-column filter.
  const unionAccounts = useMemo(() => {
    const byId = new Map<string, AccountBalance>();
    for (const col of columns) for (const b of col.balances) {
      const keep = b.account_type === "Equity" || b.net_paise !== 0;
      if (keep && !byId.has(b.account_id)) byId.set(b.account_id, b);
    }
    return Array.from(byId.values());
  }, [columns]);

  const assets = unionAccounts.filter((b) => b.account_type === "Asset");
  const liabilities = unionAccounts.filter((b) => b.account_type === "Liability");
  const equity = unionAccounts.filter((b) => b.account_type === "Equity");

  // Grand totals per column are the backend's own authoritative figures —
  // never re-derived from the union above.
  const totalAssetsByCol = columns.map((c) => c.totals.assets);
  const totalLiabByCol = columns.map((c) => c.totals.liab);
  const totalEquityByCol = columns.map((c) => c.totals.equity);
  const totalLiabEquityByCol = columns.map((c) => c.totals.liabEquity);
  const isBalanced = columns.length === 0 || columns.every((c) => c.totals.balanced);

  // The backend's caption is the truth (it reads the CA's own
  // schedule_iii_mapping); bsBucket() is only a fallback for the brief window
  // where the frontend has redeployed ahead of the backend. Exactly the shape
  // the P&L tab already uses — see captionOf in ProfitAndLoss above.
  const captionOf = (b: AccountBalance) =>
    b.schedule_iii_caption ?? bsBucket(b.account_type, b.account_subtype);

  const assetBuckets = groupBy(assets, captionOf);
  const liabBuckets = groupBy(liabilities, captionOf);
  const equityBuckets = groupBy(equity, captionOf);
  // Search by code or name; chooses which account rows are drawn and nothing else (POST-A-136).
  const [filter, setFilter] = useState<TrialBalanceFilter>(NO_FILTER);
  useEffect(() => { setFilter(NO_FILTER); }, [clientId]);
  const everyAccount = [...assets, ...liabilities, ...equity];

  // Same defence-in-depth as the P&L tab (see ProfitAndLoss above): the Total
  // Assets/Liabilities/Equity figures are the backend's own totals, computed
  // independently of this grouping — so a caption not in the ORDER lists would
  // otherwise vanish from the visible breakdown while the total stayed
  // (invisibly) correct. Rendering anything uncovered anyway means that can
  // never again go unnoticed the way Cost of Materials Consumed did, and it
  // matters more now that the caption comes from the server: a caption added
  // to the engine reaches this screen before anybody edits these arrays.
  const assetExtraBuckets = Object.keys(assetBuckets).filter((k) => !BS_ASSET_ORDER.includes(k));
  const liabExtraBuckets = Object.keys(liabBuckets).filter((k) => !BS_LIAB_ORDER.includes(k));
  const eqExtraBuckets = Object.keys(equityBuckets).filter((k) => !BS_EQ_ORDER.includes(k));

  const BasisToggle = () => (
    <div className="flex rounded border border-ps-border overflow-hidden text-xs">
      <button onClick={() => updateBasis("accrual")} className={`px-3 py-1 font-medium transition-colors ${basis === "accrual" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>Accrual</button>
      <button onClick={() => updateBasis("cash")} className={`px-3 py-1 font-medium border-l border-ps-border transition-colors ${basis === "cash" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>Cash</button>
    </div>
  );

  // CSV export — plain rupee numbers (no ₹ prefix / comma grouping), one
  // column per displayed period.
  const buildBsExportRows = (): Record<string, string>[] => {
    const rows: Record<string, string>[] = [];
    const pushRow = (section: string, particulars: string, values: number[]) => {
      const row: Record<string, string> = { section, particulars };
      columns.forEach((c, i) => { row[c.label] = ((values[i] ?? 0) / 100).toFixed(2); });
      rows.push(row);
    };
    [...BS_EQ_ORDER, ...eqExtraBuckets].forEach((bucket) => {
      (equityBuckets[bucket] ?? []).forEach((item) => pushRow(bucket, item.account_name, columnMaps.map((m) => m.get(item.account_id) ?? 0)));
    });
    pushRow("", "Total Equity", totalEquityByCol);
    [...BS_LIAB_ORDER, ...liabExtraBuckets].forEach((bucket) => {
      (liabBuckets[bucket] ?? []).forEach((item) => pushRow(bucket, item.account_name, columnMaps.map((m) => m.get(item.account_id) ?? 0)));
    });
    pushRow("", "Total Liabilities", totalLiabByCol);
    [...BS_ASSET_ORDER, ...assetExtraBuckets].forEach((bucket) => {
      (assetBuckets[bucket] ?? []).forEach((item) => pushRow(bucket, item.account_name, columnMaps.map((m) => m.get(item.account_id) ?? 0)));
    });
    pushRow("", "Total Assets", totalAssetsByCol);
    return rows;
  };
  const bsExportColumns: Column<Record<string, string>>[] = [
    { key: "section", header: "Section", accessor: (r) => r.section },
    { key: "particulars", header: "Particulars", accessor: (r) => r.particulars },
    ...columns.map((c, i): Column<Record<string, string>> => ({ key: `col${i}`, header: `${c.label} (₹)`, accessor: (r) => r[c.label] ?? "" })),
  ];
  const bsExportDisabled = !loaded || unionAccounts.length === 0;

  return (
    <div className="max-w-ps-data mx-auto flex flex-col gap-4 lg:flex-row-reverse lg:items-start">
      <StatementShapePanel idPrefix="bs" shape={shape} onChange={setShape} open={shaping} yearBefore={yearBefore} />
      <div className="min-w-0 flex-1 space-y-4">
      {/* The report's name is the heading above it in Reports, so the controls stand alone here. */}
      <div className="flex items-center justify-end flex-wrap gap-2">
        <div className="flex items-center gap-2 flex-wrap print:hidden">
          <StatementShapeButton open={shaping} onToggle={() => setShaping((v) => !v)} shape={shape} yearBefore={yearBefore} />
          <PeriodPicker
            mode={periodMode} onModeChange={setPeriodMode} financialYear={financialYear}
            onFinancialYearChange={onFinancialYearChange}
            customFrom={customFrom} customTo={customTo} onCustomFromChange={setCustomFrom} onCustomToChange={setCustomTo}
            ariaLabel="As of / period"
          />
          <BasisToggle />
          <button disabled={loading} onClick={() => load(true)} className="disabled:opacity-40 p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label"><RefreshCw size={13} className={loading ? "animate-spin" : ""} /></button>
          {/* The server-made Balance Sheet as at the period's end, from the same function the columns call (POST-B-171). */}
          <ReportExportButtons report="balance-sheet" clientId={clientId} formats={["pdf", "xlsx"]}
            params={{ as_of_date: overall.end, basis }} disabled={bsExportDisabled} />
          <button
            onClick={() => {
              // A period whose read failed is refused in words, never written as 0.00 (POST-A-464).
              const refused = unreadColumnsSentence(columns, "balance sheet");
              if (refused) { toast({ title: refused, variant: "destructive" }); return; }
              downloadCsv(`balance-sheet-${financialYear}.csv`, toCsv(buildBsExportRows(), bsExportColumns));
            }}
            disabled={bsExportDisabled}
            className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label"
            title="Export CSV"
          >
            <Download size={13} />
          </button>
          <button onClick={() => window.print()} className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label" title="Print"><Printer size={13} /></button>
        </div>
      </div>

      {/* Why a requested column split did not happen — see ProfitAndLoss. */}
      {splitNotice && (
        <div role="status" className="bg-ps-bg border border-ps-border rounded px-3 py-2 text-xs text-ps-label">
          {splitNotice}
        </div>
      )}

      {/* Cash basis disclaimer — Companies Act §128 */}
      {basis === "cash" && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded px-3 py-2 text-xs text-state-attention">
          Cash basis — management reporting only (IT Act §145). Companies Act §128 requires accrual for statutory accounts. Unpaid receivables and payables are excluded from this view.
        </div>
      )}

      {loading && <StatementSkeleton sections={3} rowsPerSection={3} />}

      {!loading && loaded && everyAccount.length > 0 && (
        <StatementFilterBar idPrefix="bs" accounts={everyAccount} filter={filter} onChange={setFilter} />
      )}

      {!loading && loaded && (
        <div className="space-y-4">
          {columns.length > 1 && (
            <p className="text-3xs text-ps-hint">
              {comparing
                ? `As at the end of ${columns[0]?.label}, with the same day a year before (${columns[1]?.label}) beside it`
                : `${columns.length} snapshots, each as of the end of its period: ${columns[0]?.label} – ${columns[columns.length - 1]?.label}`}
            </p>
          )}
          <div className="bg-white rounded-xl border border-ps-border overflow-x-auto shadow-sm">
            <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
              <p className="text-xs font-bold text-ps-label uppercase tracking-wide">I. Equity & Liabilities{basis === "cash" ? " (Cash Basis)" : ""}</p>
            </div>
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-ps-border text-ps-label text-3xs bg-ps-bg">
                  <th className="px-5 py-2 text-left font-semibold">Particulars</th>
                  {columns.map((c, i) => <th key={i} className="px-4 py-2 text-right font-semibold whitespace-nowrap">{c.label} (₹)</th>)}
                </tr>
              </thead>
              <tbody>
                <tr><td colSpan={columns.length + 1} className="px-5 py-2 font-semibold text-ps-body bg-ps-bg text-3xs uppercase tracking-wide"><div>(A) Equity</div></td></tr>
                {[...BS_EQ_ORDER, ...eqExtraBuckets].map((bucket) => { const items = equityBuckets[bucket] ?? []; if (!items.length) return null; return <BSSectionRows key={bucket} label={bucket} items={items} columnMaps={columnMaps} onDrillDown={onDrillDown} filter={filter} />; })}
                <tr className="border-t border-ps-border font-semibold">
                  <td className="px-5 py-2.5 text-ps-ink">Total Equity</td>
                  {totalEquityByCol.map((v, i) => <td key={i} className="px-4 py-2.5 text-right font-mono text-ps-ink">{fmt(v)}</td>)}
                </tr>
                <tr><td colSpan={columns.length + 1} className="px-5 py-2 font-semibold text-ps-body bg-ps-bg text-3xs uppercase tracking-wide"><div>(B) Liabilities</div></td></tr>
                {[...BS_LIAB_ORDER, ...liabExtraBuckets].map((bucket) => { const items = liabBuckets[bucket] ?? []; if (!items.length) return null; return <BSSectionRows key={bucket} label={bucket} items={items} columnMaps={columnMaps} onDrillDown={onDrillDown} filter={filter} />; })}
                <tr className="border-t border-ps-border font-semibold">
                  <td className="px-5 py-2.5 text-ps-ink">Total Liabilities</td>
                  {totalLiabByCol.map((v, i) => <td key={i} className="px-4 py-2.5 text-right font-mono text-ps-ink">{fmt(v)}</td>)}
                </tr>
                <tr className="border-t-2 border-ps-border-strong font-bold bg-ps-bg">
                  <td className="px-5 py-3 text-ps-ink text-sm">Total Equity & Liabilities</td>
                  {totalLiabEquityByCol.map((v, i) => <td key={i} className="px-4 py-3 text-right font-mono text-ps-ink text-sm">{fmt(v)}</td>)}
                </tr>
              </tbody>
            </table>
          </div>
          <div className="bg-white rounded-xl border border-ps-border overflow-x-auto shadow-sm">
            <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
              <p className="text-xs font-bold text-ps-label uppercase tracking-wide">II. Assets{basis === "cash" ? " (Cash Basis)" : ""}</p>
            </div>
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-ps-border text-ps-label text-3xs bg-ps-bg">
                  <th className="px-5 py-2 text-left font-semibold">Particulars</th>
                  {columns.map((c, i) => <th key={i} className="px-4 py-2 text-right font-semibold whitespace-nowrap">{c.label} (₹)</th>)}
                </tr>
              </thead>
              <tbody>
                {[...BS_ASSET_ORDER, ...assetExtraBuckets].map((bucket) => { const items = assetBuckets[bucket] ?? []; if (!items.length) return null; return <BSSectionRows key={bucket} label={bucket} items={items} columnMaps={columnMaps} onDrillDown={onDrillDown} filter={filter} />; })}
                <tr className="border-t-2 border-ps-border-strong font-bold bg-ps-bg">
                  <td className="px-5 py-3 text-ps-ink text-sm">Total Assets</td>
                  {totalAssetsByCol.map((v, i) => <td key={i} className="px-4 py-3 text-right font-mono text-ps-ink text-sm">{fmt(v)}</td>)}
                </tr>
              </tbody>
            </table>
          </div>
          {/* A placement the engine makes by reading and not by the text's words is said under the statement, once, with the
              accounts it reaches in any period shown (POST-A-726 point (11)). The sentence is the server's. */}
          {statementReadings(columns).map((r) => (
            <div key={r.sentence} role="note" className="rounded-lg border border-ps-border bg-ps-bg px-4 py-3 text-xs text-ps-body">
              <p>{r.sentence}</p>
              <p className="mt-1 text-ps-label">Accounts: {r.accounts.join(", ")}</p>
            </div>
          ))}
          <div className={`rounded-lg px-4 py-3 text-xs font-medium ${isBalanced ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
            {isBalanced ? "✓ Balance Sheet balances — Assets = Equity + Liabilities" : "✗ Out of balance in at least one period — check for unposted entries"}
          </div>
          {columns.some((c) => c.error) ? (
            <div className="text-center py-8">
              <p className="text-sm text-state-problem font-medium mb-2">
                Couldn&apos;t load {columns.filter((c) => c.error).length > 1 ? "some periods" : "this report"} — the request failed or timed out.
              </p>
              <button disabled={loading} onClick={() => load(true)} className="disabled:opacity-40 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
            </div>
          ) : unionAccounts.length === 0 && (
            <EmptyState
              className="py-8"
              title="No posted journal entries found for this client"
              description="The balance sheet is built from posted entries. Record a sale, a purchase, a bank line or a journal for this client and it appears here once posted."
            />
          )}
        </div>
      )}
      </div>
    </div>
  );
}

/** Each reading once across the periods shown, with the union of the accounts it reaches. */
function statementReadings(columns: BSColumnResult[]): { sentence: string; accounts: string[] }[] {
  const bySentence = new Map<string, Set<string>>();
  for (const c of columns) {
    for (const r of c.readings ?? []) {
      const set = bySentence.get(r.sentence) ?? new Set<string>();
      for (const a of r.accounts ?? []) set.add(a);
      bySentence.set(r.sentence, set);
    }
  }
  return [...bySentence].map(([sentence, set]) => ({ sentence, accounts: [...set].sort() }));
}

function BSSectionRows({
  label, items, columnMaps, onDrillDown, filter = NO_FILTER,
}: {
  label: string; items: AccountBalance[]; columnMaps: Map<string, number>[]; onDrillDown: (accountId: string) => void; filter?: TrialBalanceFilter;
}) {
  const [open, setOpen] = useState(true);
  // The caption's figure is the sum of ALL its accounts; the filter chooses only which account rows are drawn under it (POST-A-136).
  const totals = columnMaps.map((m) => items.reduce((s, b) => s + (m.get(b.account_id) ?? 0), 0));
  const drawn = filterStatementRows(items, filter);
  return (
    <>
      <tr className="cursor-pointer hover:bg-ps-bg" onClick={() => setOpen((o) => !o)}>
        <td className="px-5 py-2 text-ps-body font-medium pl-8">{label}</td>
        {totals.map((t, i) => <td key={i} className="px-4 py-2 text-right font-mono text-ps-body">{fmt(t)}</td>)}
      </tr>
      {open && drawn.map((item) => {
        const drillable = isDrillableAccount(item.account_id);
        return (
          <tr key={item.account_id} className={drillable ? "text-ps-hint hover:bg-ps-bg cursor-pointer" : "text-ps-hint"} onClick={drillable ? () => onDrillDown(item.account_id) : undefined}>
            <td className={`px-5 py-1.5 pl-14 ${drillable ? "hover:text-link hover:underline" : ""}`}>{item.account_name}</td>
            {columnMaps.map((m, i) => <td key={i} className={`px-4 py-1.5 text-right font-mono ${drillable ? "hover:text-link hover:underline" : ""}`}>{fmt(m.get(item.account_id) ?? 0)}</td>)}
          </tr>
        );
      })}
    </>
  );
}
