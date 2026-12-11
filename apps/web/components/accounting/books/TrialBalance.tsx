"use client";

import { useEffect, useState, useCallback, useMemo } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import { RefreshCw } from "lucide-react";
import { formatPaise } from "@/lib/services/formatting";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { api } from "@/lib/api";
import { cachedReport, reportKey } from "@/lib/accounting/reportCache";
import PeriodPicker from "@/components/PeriodPicker";
import { splitPeriodColumns, type PeriodMode, type LedgerSpan } from "@/lib/dates/periods";
import { readStatementShape, writeStatementShape, type StatementShape } from "@/lib/reports/statementShape";
import { TableSkeleton } from "@/components/ui/skeleton";
import { type TrialRow, type TBApiData } from "@/lib/accounting/statementShapes";
import { NO_FILTER, accountCounts, filterNotice, filterRows, isFiltering, typeChoices, type TrialBalanceFilter } from "@/lib/accounting/trialBalanceFilter";
import { fmt } from "@/components/accounting/books/shared";

/** The client's Trial Balance. Moved out of the client Accounting page unchanged (the owner's decision of 11-12-2026, IST: a report opens in Reports). */

// ── Trial Balance ──────────────────────────────────────────────────────────

export function TrialBalance({ clientId, financialYear, onFinancialYearChange, onDrillDown, ledgerSpan }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void; onDrillDown: (accountId: string) => void; ledgerSpan: LedgerSpan }) {
  const searchParams = useSearchParams();
  const router = useRouter();
  const basis = (searchParams.get("basis") as "accrual" | "cash") ?? "accrual";

  const [rows, setRows] = useState<TrialRow[]>([]);
  // Authoritative totals come from the backend — never recomputed here.
  const [totals, setTotals] = useState({ debit: 0, credit: 0, balanced: true });
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  // True when the LAST load attempt failed (error/timeout) rather than
  // genuinely finding zero posted entries — a large ledger can otherwise look
  // bookless when the report simply couldn't load (found via a real 500 on a
  // paginated fetch for a 12k-entry client; see domain/reporting/sources.py).
  const [loadFailed, setLoadFailed] = useState(false);
  // ACC-08 — whether the payload we hold IS a period trial balance, and the
  // backend's sentence when it could not be. Both come off the response.
  const [periodic, setPeriodic] = useState(false);
  const [periodGap, setPeriodGap] = useState<string | null>(null);
  // POST-A-136. What the search box and the type filter have chosen to DRAW. They narrow the rows and nothing else: every total on the
  // screen is the server's, for all of the accounts, and the screen says so while a filter is on.
  const [filter, setFilter] = useState<TrialBalanceFilter>(NO_FILTER);

  // A trial balance is a point-in-time statement, so the picker's END date is
  // the whole of it — exactly how Balance Sheet uses the same control. Until
  // now this tab read `const { end } = fyDateRange(financialYear)` and could
  // only ever show the financial year end, so "where did the books stand at 30
  // September" was unreachable while the endpoint took any as_of_date.
  //
  // No granularity: a trial balance is one column of accounts by definition. The period is held in the address (POST-A-707),
  // so a trial balance as at a chosen day can be linked and saved under "My reports".
  const shape = readStatementShape(searchParams);
  const setShape = (next: StatementShape) =>
    router.replace(`?${writeStatementShape(new URLSearchParams(searchParams.toString()), { ...next, by: "total", compare: false }).toString()}`, { scroll: false });
  const periodMode = shape.period;
  const customFrom = shape.from;
  const customTo = shape.to;
  const setPeriodMode = (period: PeriodMode) => setShape({ ...shape, period });
  const setCustomFrom = (from: string) => setShape({ ...shape, from });
  const setCustomTo = (to: string) => setShape({ ...shape, to });
  const period = useMemo(
    () => splitPeriodColumns(periodMode, financialYear, { from: customFrom, to: customTo }, "total", undefined, ledgerSpan)[0],
    [periodMode, financialYear, customFrom, customTo, ledgerSpan],
  );
  const asOf = period.end;
  // ACC-08. The picker has always had a START and the trial balance never sent
  // it, so choosing a financial year only moved the as-at date: the Profit and
  // Loss rows still carried every year since the books began, and nothing
  // corrects that over time because this product posts no closing entries.
  // Sending it makes this a PERIOD trial balance — opening, movement, closing,
  // with a derived "Surplus brought forward" row carrying the prior result.
  const periodStart = period.start;

  const updateBasis = (b: "accrual" | "cash") => {
    const params = new URLSearchParams(searchParams.toString());
    params.set("basis", b);
    router.replace(`?${params.toString()}`, { scroll: false });
  };

  const load = useCallback(async (force?: boolean) => {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true);
    // Both bases are computed server-side from the same posted ledger, scoped to
    // this client (IT Act §145). The frontend only passes parameters (CLAUDE.md).
    try {
      const res = (await cachedReport(
        // Keyed on the as-of DATE, not the financial year: two periods ending on
        // different days are different statements, and an FY key would serve the
        // first one back for the second.
        reportKey([clientId, periodStart, asOf, basis, "tb"]),
        () => api.accounting.trialBalance({
          basis, as_of_date: asOf, start_date: periodStart, client_id: clientId }),
        { force },
      )) as { success: boolean; data: TBApiData | null };
      if (res.success && res.data) {
        setRows(res.data.lines ?? []);
        setTotals({
          debit: res.data.total_debit_paise,
          credit: res.data.total_credit_paise,
          balanced: res.data.is_balanced,
        });
        // Read from the RESPONSE, never from what we asked for: cash basis
        // cannot answer a period and says so, and rendering opening columns
        // over an inception-to-date payload would label a cumulative figure
        // as a period one.
        setPeriodic(!!res.data.start_date);
        setPeriodGap(res.data.period_gap ?? null);
        setLoadFailed(false);
      } else {
        // res.success===false only ever comes from a backend error path — a
        // genuinely empty ledger still returns success=true with empty lines.
        setRows([]);
        setTotals({ debit: 0, credit: 0, balanced: true });
        setPeriodic(false);
        setPeriodGap(null);
        setLoadFailed(true);
      }
    } catch {
      // Backend error/timeout — degrade to empty, never an infinite skeleton
      // (audit M17), but flagged so the UI shows a retry banner rather than
      // rendering as if this client has no transactions.
      setRows([]);
      setTotals({ debit: 0, credit: 0, balanced: true });
      setLoadFailed(true);
    } finally {
      setLoading(false); setLoaded(true);
    }
  }, [clientId, asOf, periodStart, basis]);

  useEffect(() => { load(); }, [load]);

  // Display totals are the backend's authoritative figures (single source of truth).
  const grandDebit = totals.debit;
  const grandCredit = totals.credit;
  const isBalanced = totals.balanced;
  const visibleRows = useMemo(() => filterRows(rows, filter), [rows, filter]);
  const typeOptions = useMemo(() => typeChoices(rows), [rows]);
  const accountsShown = accountCounts(rows, filter);
  const filterSentence = filterNotice(accountsShown.shown, accountsShown.total, filter);
  // Another client's accounts are a different list: a search typed for one is not carried to the next.
  useEffect(() => { setFilter(NO_FILTER); }, [clientId]);

  // The Opening and This-period columns have no backend-authoritative grand
  // total of their own — the server sends only the CLOSING pair above — so the
  // footer used to leave both blank, under a single wide "Total" cell that
  // spanned straight over them. They are summed here from `rows`, which is
  // already the whole (small, one-row-per-account) trial balance the screen
  // has just rendered — not a read proportional to transaction volume, and
  // nothing the closing pair's own single-source-of-truth note above applies
  // to, since that note is about not RECOMPUTING the closing figures the
  // server already gives.
  const openingTotals = useMemo(() => rows.reduce((acc, r) => ({
    debit: acc.debit + (r.opening_debit_paise ?? 0),
    credit: acc.credit + (r.opening_credit_paise ?? 0),
  }), { debit: 0, credit: 0 }), [rows]);
  const periodTotals = useMemo(() => rows.reduce((acc, r) => ({
    debit: acc.debit + (r.period_debit_paise ?? 0),
    credit: acc.credit + (r.period_credit_paise ?? 0),
  }), { debit: 0, credit: 0 }), [rows]);

  return (
    <div className="space-y-4 mx-auto max-w-ps-data">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <p className="text-xs font-semibold text-ps-body">
          Trial Balance — {periodic ? `${periodStart} to ${asOf}` : `as at ${asOf}`}
        </p>
        <div className="flex items-center gap-2 flex-wrap">
          <PeriodPicker
            mode={periodMode} onModeChange={setPeriodMode} financialYear={financialYear}
            onFinancialYearChange={onFinancialYearChange}
            customFrom={customFrom} customTo={customTo}
            onCustomFromChange={setCustomFrom} onCustomToChange={setCustomTo}
            ariaLabel="As at"
          />
          {/* Accrual | Cash toggle — IT Act Section 145 */}
          <div className="flex rounded border border-ps-border overflow-hidden text-xs">
            <button onClick={() => updateBasis("accrual")} className={`px-3 py-1 font-medium transition-colors ${basis === "accrual" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>Accrual</button>
            <button onClick={() => updateBasis("cash")} className={`px-3 py-1 font-medium border-l border-ps-border transition-colors ${basis === "cash" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>Cash</button>
          </div>
          <button disabled={loading} onClick={() => load(true)} className="disabled:opacity-40 p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label"><RefreshCw size={13} className={loading ? "animate-spin" : ""} /></button>
          {/* The server builds this PDF from the same trial_balance call the
              screen made, with the same window and basis (accounting-16). The
              spreadsheet is the XLSX button on the Reports tab. */}
          <ReportExportButtons report="trial-balance" clientId={clientId}
            params={{ as_of_date: asOf, start_date: periodStart, basis }}
            disabled={loading || !loaded || loadFailed} />
        </div>
      </div>
      {basis === "cash" && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded px-3 py-2 text-xs text-state-attention">
          Cash basis — management reporting only (IT Act §145). GST returns remain invoice-based per CGST Act.
        </div>
      )}
      {/* ACC-08. The backend's sentence, shown because the alternative is a
          report that looks like the year and is not one. */}
      {periodGap && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded px-3 py-2 text-xs text-state-attention">
          {periodGap}
        </div>
      )}
      {loading ? <TableSkeleton cols={5} rows={6} /> : loaded && rows.length > 0 ? (
        <>
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="tb-search" className="sr-only">Search accounts by code or name</label>
          <input id="tb-search" type="search" value={filter.query} placeholder="Search by code or name"
            onChange={(e) => setFilter((f) => ({ ...f, query: e.target.value }))}
            className="text-xs px-2.5 py-1.5 border border-ps-border rounded-lg w-64 focus:outline-none focus:ring-1 focus:ring-brand" />
          <label htmlFor="tb-type" className="sr-only">Account type</label>
          <select id="tb-type" value={filter.type} onChange={(e) => setFilter((f) => ({ ...f, type: e.target.value }))}
            className="text-xs px-2.5 py-1.5 border border-ps-border rounded-lg bg-white">
            <option value="">All types</option>
            {typeOptions.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
          {isFiltering(filter) && (
            <button type="button" onClick={() => setFilter(NO_FILTER)} className="text-xs text-brand underline">Clear</button>
          )}
        </div>
        {filterSentence && <p role="status" className="text-xs text-ps-label">{filterSentence}</p>}
        {/* Below laptop width the box scrolls sideways rather than cutting off what does not fit (POST-B-280), and on a phone the
            one-period view drops the Code and Type columns: each moves under the account's name, so the name, the debit and the
            credit fit across the screen. The period view keeps every column and scrolls. */}
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden max-lg:overflow-x-auto shadow-sm">
          <table className="w-full text-xs">
            <thead>
              {periodic && (
                <tr className="text-ps-label text-3xs bg-ps-bg">
                  <th colSpan={3} />
                  <th colSpan={2} className="px-3 pt-2 text-center font-semibold">Opening</th>
                  <th colSpan={2} className="px-3 pt-2 text-center font-semibold">This period</th>
                  <th colSpan={2} className="px-4 pt-2 text-center font-semibold">Closing</th>
                </tr>
              )}
              <tr className="border-b border-ps-border text-ps-label">
                <th className={`px-4 py-3 text-left font-semibold${periodic ? "" : " max-sm:hidden"}`}>Code</th>
                <th className="px-3 py-3 text-left font-semibold max-sm:px-2">Account</th>
                <th className={`px-3 py-3 text-left font-semibold${periodic ? "" : " max-sm:hidden"}`}>Type</th>
                {periodic && <th className="px-3 py-3 text-right font-semibold max-sm:px-2">Dr (₹)</th>}
                {periodic && <th className="px-3 py-3 text-right font-semibold max-sm:px-2">Cr (₹)</th>}
                {periodic && <th className="px-3 py-3 text-right font-semibold max-sm:px-2">Dr (₹)</th>}
                {periodic && <th className="px-3 py-3 text-right font-semibold max-sm:px-2">Cr (₹)</th>}
                <th className="px-3 py-3 text-right font-semibold max-sm:px-2">{periodic ? "Dr (₹)" : "Debit (₹)"}</th>
                <th className="px-4 py-3 text-right font-semibold max-sm:px-2">{periodic ? "Cr (₹)" : "Credit (₹)"}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {visibleRows.length === 0 && (
                <tr><td colSpan={periodic ? 9 : 5} className="px-4 py-6 text-center text-ps-hint"><div>No account matches. <button type="button" onClick={() => setFilter(NO_FILTER)} className="text-brand underline">Clear the search</button></div></td></tr>
              )}
              {visibleRows.map((r) => {
                // The brought-forward surplus is DERIVED, not an account, so it
                // has no ledger to drill into — the same reason the Balance
                // Sheet's "__retained__" row is not a link.
                const derived = r.account_id.startsWith("__");
                return (
                <tr key={r.account_id}
                    className={derived ? "bg-ps-bg" : "hover:bg-ps-bg cursor-pointer"}
                    onClick={derived ? undefined : () => onDrillDown(r.account_id)}>
                  <td className={`px-4 py-2 font-mono text-ps-label${periodic ? "" : " max-sm:hidden"}`}>{r.account_code}</td>
                  <td className={`px-3 py-2 font-medium text-ps-ink max-sm:px-2 ${derived ? "italic" : "hover:text-link hover:underline"}`}>
                    {r.account_name}
                    {!periodic && (r.account_code || r.account_type) && (
                      <span className="sm:hidden mt-0.5 block text-3xs font-normal not-italic text-ps-hint">
                        <span className="font-mono">{r.account_code}</span>{r.account_code && r.account_type ? " · " : ""}{r.account_type}
                      </span>
                    )}
                  </td>
                  <td className={`px-3 py-2 text-ps-hint${periodic ? "" : " max-sm:hidden"}`}>{r.account_type}</td>
                  {periodic && <td className="px-3 py-2 text-right font-mono text-ps-hint">{(r.opening_debit_paise ?? 0) > 0 ? fmt(r.opening_debit_paise!) : "—"}</td>}
                  {periodic && <td className="px-3 py-2 text-right font-mono text-ps-hint">{(r.opening_credit_paise ?? 0) > 0 ? fmt(r.opening_credit_paise!) : "—"}</td>}
                  {periodic && <td className="px-3 py-2 text-right font-mono text-ps-label">{(r.period_debit_paise ?? 0) > 0 ? fmt(r.period_debit_paise!) : "—"}</td>}
                  {periodic && <td className="px-3 py-2 text-right font-mono text-ps-label">{(r.period_credit_paise ?? 0) > 0 ? fmt(r.period_credit_paise!) : "—"}</td>}
                  <td className={`px-3 py-2 text-right font-mono text-ps-body max-sm:px-2 ${derived ? "" : "hover:text-link hover:underline"}`}>{r.total_debit_paise > 0 ? fmt(r.total_debit_paise) : "—"}</td>
                  <td className={`px-4 py-2 text-right font-mono text-ps-body max-sm:px-2 ${derived ? "" : "hover:text-link hover:underline"}`}>{r.total_credit_paise > 0 ? fmt(r.total_credit_paise) : "—"}</td>
                </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr className="border-t-2 border-ps-border font-semibold">
                <td colSpan={3} className={`px-4 py-3 text-ps-body text-sm${periodic ? "" : " max-sm:hidden"}`}>Total</td>
                {/* On a phone the one-period view has one column before the figures, not three. */}
                {!periodic && <td className="sm:hidden px-2 py-3 text-ps-body text-sm">Total</td>}
                {periodic && <td className="px-3 py-3 text-right font-mono text-ps-ink text-sm max-sm:px-2 max-sm:text-xs">{formatPaise(openingTotals.debit)}</td>}
                {periodic && <td className="px-3 py-3 text-right font-mono text-ps-ink text-sm max-sm:px-2 max-sm:text-xs">{formatPaise(openingTotals.credit)}</td>}
                {periodic && <td className="px-3 py-3 text-right font-mono text-ps-ink text-sm max-sm:px-2 max-sm:text-xs">{formatPaise(periodTotals.debit)}</td>}
                {periodic && <td className="px-3 py-3 text-right font-mono text-ps-ink text-sm max-sm:px-2 max-sm:text-xs">{formatPaise(periodTotals.credit)}</td>}
                <td className="px-3 py-3 text-right font-mono text-ps-ink text-sm max-sm:px-2 max-sm:text-xs">{formatPaise(grandDebit)}</td>
                <td className="px-4 py-3 text-right font-mono text-ps-ink text-sm max-sm:px-2 max-sm:text-xs">{formatPaise(grandCredit)}</td>
              </tr>
              <tr><td colSpan={periodic ? 9 : 5} className="px-4 pb-3">{isBalanced ? <span className="text-xs text-state-ready font-medium">✓ Trial Balance is balanced</span> : <span className="text-xs text-state-problem font-medium">✗ Out of balance by {formatPaise(Math.abs(grandDebit - grandCredit))}</span>}</td></tr>
            </tfoot>
          </table>
        </div>
        </>
      ) : loaded ? (
        loadFailed ? (
          <div className="text-center py-12" role="alert">
            <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load the trial balance — the request failed or timed out.</p>
            <button disabled={loading} onClick={() => load(true)} className="disabled:opacity-40 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
          </div>
        ) : (
          <div className="text-center py-12 text-ps-hint text-sm">No posted journal entries as at {asOf}.</div>
        )
      ) : null}
    </div>
  );
}
