"use client";

/**
 * The foreign-currency reports of one client, moved out of the Accounting tab's file into the client's
 * Reports page (POST-A-680), unchanged: what each view reads and computes is what it was.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import FxRevaluationPanel from "@/components/accounting/FxRevaluationPanel";
import PeriodPicker from "@/components/PeriodPicker";
import { TableSkeleton } from "@/components/ui/skeleton";
import { formatPaise, formatMoney } from "@/lib/services/formatting";
import { formatDate } from "@/lib/dates/format";
import { failureSentence } from "@/lib/api/failureSentence";
import { ErrorState } from "@/components/ui/states";
import { splitPeriodColumns, type PeriodMode, type LedgerSpan } from "@/lib/dates/periods";
import { Select } from "@/components/ui/field";

// ── FX Reports (Multi-Currency Phase 5) ──────────────────────────────────────
// Read-only foreign-exchange reporting. EVERY figure is computed server-side
// (services.fx_reporting_service) from posted accounting data; the component only
// presents it (CLAUDE.md — zero business logic in the frontend). The base (INR)
// amounts stay authoritative; foreign figures are display memo. For an INR-only
// client every report is empty, so this tab simply shows "no FX activity".

type FXView = "exposure" | "realized" | "unrealized" | "open" | "audit";
const FX_VIEWS: { id: FXView; label: string }[] = [
  { id: "exposure",   label: "Exposure" },
  { id: "realized",   label: "Realized" },
  { id: "unrealized", label: "Unrealized" },
  { id: "open",       label: "Open Balances" },
  { id: "audit",      label: "Rate Audit" },
];

interface FXExposureRow {
  currency: string;
  /** The currency master's exponent, sent by the server on every row; `null` = the master does not hold the code. */
  minor_unit?: number | null;
  receivable_foreign_minor: number; receivable_base_paise: number;
  payable_foreign_minor: number; payable_base_paise: number;
  bank_foreign_minor: number; bank_base_paise: number;
  net_foreign_minor: number; net_base_paise: number;
}
interface FXRealizedData {
  gain_paise: number; loss_paise: number; net_paise: number;
  lines: { date: string; document_type: string; currency: string; settlement_rate: string | null; base_delta_paise: number; is_gain: boolean }[];
  by_currency: { currency: string; gain_paise: number; loss_paise: number; net_paise: number }[];
}
interface FXUnrealizedData {
  net_paise: number;
  lines: { period_end: string; currency: string; item_type: string; closing_rate: string | null; cumulative_delta_paise: number; runs: number }[];
  by_currency: { currency: string; net_paise: number }[];
}
interface FXOpenDoc { document_type?: string; doc_no: string; currency: string; minor_unit?: number | null; exchange_rate: string; foreign_outstanding_minor: number; base_outstanding_paise: number }
interface FXOpenData {
  receivables: FXOpenDoc[]; payables: FXOpenDoc[];
  bank_accounts: { name: string; currency: string; minor_unit?: number | null; foreign_balance_minor: number; base_balance_paise: number }[];
}
interface FXAuditData {
  overridden_count: number;
  documents: { document_type?: string; document_no: string; date: string; currency: string; exchange_rate: string; rate_source: string | null; rate_type: string | null; rate_overridden: boolean }[];
  adjustments: { date: string; kind: string; currency: string; settlement_rate: string | null; closing_rate: string | null; base_delta_paise: number }[];
}

/** A credit or a debit note among the invoices and the bills is said to be one (POST-A-585): what is left of it stands below nil. */
const NOTE: Record<string, string> = { credit_note: "credit note", sales_debit_note: "debit note", debit_note: "debit note", purchase_credit_note: "credit note" };
const noteTag = (documentType: string | undefined) => (documentType && NOTE[documentType] ? <span className="ml-1.5 text-3xs text-ps-hint">{NOTE[documentType]}</span> : null);

/** Where a rate came from, for a reader: a note takes the one frozen on the document it corrects. */
const RATE_FROM: Record<string, string> = { document: "The document it corrects" };

function CcyBadge({ code }: { code: string }) {
  return <span className="inline-flex items-center rounded-full bg-brand-surface px-2 py-0.5 text-3xs font-semibold text-brand">{code}</span>;
}

/** Signed base amount, a gain in the money-in colour and a loss in the money-out one — a realized/unrealized
 *  delta is a movement of value, not a state to act on. */
function fxDelta(paise: number) {
  const cls = paise > 0 ? "text-money-in" : paise < 0 ? "text-money-out" : "text-ps-hint";
  const sign = paise > 0 ? "+" : "";
  return <span className={`font-mono ${cls}`}>{paise === 0 ? "—" : `${sign}${formatPaise(paise)}`}</span>;
}

export function FXReports({ clientId, financialYear, onFinancialYearChange, ledgerSpan }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void; ledgerSpan: LedgerSpan }) {
  const [view, setView] = useState<FXView>("exposure");
  const [ccy, setCcy] = useState<string>("all");
  const [data, setData] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  // Why the report could not be read, kept apart from a report with nothing in it: a failed read once said "No foreign-currency activity" (POST-A-033).
  const [failed, setFailed] = useState<string | null>(null);

  // Every view was locked to the financial year — exposure and open balances as
  // of year end, realized and rate audit across the whole year — so a CA could
  // not ask what the position was at any other date. One picker drives all five,
  // because the split is in how each view CONSUMES the range, not in the range:
  // the point-in-time views take its end, the flow views take both ends. That is
  // the same division Balance Sheet and P&L already make.
  const [periodMode, setPeriodMode] = useState<PeriodMode>("this_fy");
  const [customFrom, setCustomFrom] = useState("");
  const [customTo, setCustomTo] = useState("");
  const period = useMemo(
    () => splitPeriodColumns(periodMode, financialYear, { from: customFrom, to: customTo }, "total", undefined, ledgerSpan)[0],
    [periodMode, financialYear, customFrom, customTo, ledgerSpan],
  );
  // Which half of the picker a view actually uses — stated once, so the label
  // under the toolbar cannot drift from what was requested.
  const isPointInTime = view === "exposure" || view === "unrealized" || view === "open";

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true); setLoaded(false); setFailed(null);
    const { start, end } = period;
    type FXResp = { success: boolean; data: unknown };
    try {
      let res: FXResp;
      if (view === "exposure") res = await api.accounting.fxReports.exposure({ client_id: clientId, as_of: end }) as FXResp;
      else if (view === "realized") res = await api.accounting.fxReports.realized({ client_id: clientId, start_date: start, end_date: end }) as FXResp;
      else if (view === "unrealized") res = await api.accounting.fxReports.unrealized({ client_id: clientId, period_end: end }) as FXResp;
      else if (view === "open") res = await api.accounting.fxReports.openBalances({ client_id: clientId, as_of: end }) as FXResp;
      else res = await api.accounting.fxReports.rateAudit({ client_id: clientId, start_date: start, end_date: end }) as FXResp;
      setData(res.data);
    } catch (e) {
      setData(null);
      setFailed(failureSentence(e, "This report could not be read.", "read"));
    } finally {
      setLoading(false); setLoaded(true);
    }
  }, [clientId, period, view]);

  useEffect(() => { load(); }, [load]);

  const byC = <T extends { currency: string }>(rows: T[]): T[] => ccy === "all" ? rows : rows.filter((r) => r.currency === ccy);
  const currencyOptions = fxCurrencyOptions(view, data);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      <div className="flex items-center justify-between flex-wrap gap-2">
        {/* Five views are wider than a small phone: the strip scrolls in its own box there, and fits as before on a
            laptop (POST-B-280). */}
        <div className="flex max-w-full overflow-x-auto rounded border border-ps-border text-xs">
          {FX_VIEWS.map((v) => (
            <button key={v.id} onClick={() => setView(v.id)}
              className={`shrink-0 whitespace-nowrap px-3 py-1 font-medium border-l first:border-l-0 border-ps-border transition-colors ${view === v.id ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>
              {v.label}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <PeriodPicker
            mode={periodMode} onModeChange={setPeriodMode} financialYear={financialYear}
            onFinancialYearChange={onFinancialYearChange}
            customFrom={customFrom} customTo={customTo}
            onCustomFromChange={setCustomFrom} onCustomToChange={setCustomTo}
            ariaLabel="Period"
          />
          {currencyOptions.length > 0 && (
            <Select aria-label="Currency" value={ccy} onChange={(e) => setCcy(e.target.value)}
              size="sm" className="text-ps-label pl-2 py-1 w-auto">
              <option value="all">All currencies</option>
              {currencyOptions.map((c) => <option key={c} value={c}>{c}</option>)}
            </Select>
          )}
          <button aria-label="Load this report again" disabled={loading} onClick={load} className="disabled:opacity-40 p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label"><RefreshCw size={13} className={loading ? "animate-spin" : ""} /></button>
        </div>
      </div>

      {/* Three of the five views are snapshots and silently ignore the start
          date. Without saying which, "Last 3 Months" on Exposure reads as a
          three-month window when it is a position at one instant. */}
      <p className="text-xs text-ps-hint">
        {isPointInTime ? <>Position as at <span className="text-ps-label">{period.end}</span></>
                       : <>{period.label} — <span className="text-ps-label">{period.start}</span> to <span className="text-ps-label">{period.end}</span></>}
      </p>

      {loading ? <TableSkeleton cols={5} rows={5} /> : !loaded ? null : failed ? <ErrorState message={failed} onRetry={load} /> : (
        <FXReportBody view={view} data={data} byC={byC}
                     clientId={clientId} periodEnd={period.end} onPosted={load} />
      )}
    </div>
  );
}

/** Distinct currency codes available for the filter, per view. */
function fxCurrencyOptions(view: FXView, data: unknown): string[] {
  const set = new Set<string>();
  const add = (rows?: { currency: string }[]) => (rows ?? []).forEach((r) => r.currency && set.add(r.currency));
  if (view === "exposure") add((data as { by_currency?: FXExposureRow[] } | null)?.by_currency);
  else if (view === "realized") add((data as FXRealizedData | null)?.by_currency);
  else if (view === "unrealized") add((data as FXUnrealizedData | null)?.by_currency);
  else if (view === "open") { const d = data as FXOpenData | null; add(d?.receivables); add(d?.payables); add(d?.bank_accounts); }
  else add((data as FXAuditData | null)?.documents);
  return Array.from(set).sort();
}

function FXEmpty() {
  return <div className="text-center py-12 text-ps-hint text-sm">No foreign-currency activity for this period.</div>;
}

function FXReportBody({ view, data, byC, clientId, periodEnd, onPosted }: {
  view: FXView; data: unknown; byC: <T extends { currency: string }>(rows: T[]) => T[];
  // The Unrealized view carries the ACTION that writes the table it reads, so
  // it needs the client and the period end the toolbar resolved. `onPosted`
  // re-runs the same load the view already uses, rather than the panel
  // holding a second idea of what this report says.
  clientId: string; periodEnd: string; onPosted: () => void;
}) {
  const wrap = "bg-white rounded-xl border border-ps-border overflow-hidden";
  const th = "px-3 py-3 text-left font-semibold";
  const thr = "px-3 py-3 text-right font-semibold";

  if (view === "exposure") {
    const rows = byC((data as { by_currency?: FXExposureRow[] } | null)?.by_currency ?? []);
    if (rows.length === 0) return <FXEmpty />;
    return (
      <div className={wrap}>
        <table className="w-full text-xs">
          <thead><tr className="border-b border-ps-border text-ps-label bg-ps-bg">
            <th className={th}>Currency</th><th className={thr}>Receivable</th><th className={thr}>Payable</th>
            <th className={thr}>Bank</th><th className={thr}>Net (foreign)</th><th className={thr}>Net (₹ base)</th>
          </tr></thead>
          <tbody className="divide-y divide-ps-border">
            {rows.map((r) => (
              <tr key={r.currency} className="hover:bg-ps-bg">
                <td className="px-3 py-2"><CcyBadge code={r.currency} /></td>
                <td className="px-3 py-2 text-right font-mono text-ps-body">{formatMoney(r.receivable_foreign_minor, r.currency, r.minor_unit)}</td>
                <td className="px-3 py-2 text-right font-mono text-ps-body">{formatMoney(r.payable_foreign_minor, r.currency, r.minor_unit)}</td>
                <td className="px-3 py-2 text-right font-mono text-ps-body">{formatMoney(r.bank_foreign_minor, r.currency, r.minor_unit)}</td>
                <td className="px-3 py-2 text-right font-mono font-semibold text-ps-ink">{formatMoney(r.net_foreign_minor, r.currency, r.minor_unit)}</td>
                <td className="px-3 py-2 text-right font-mono text-ps-body">{formatPaise(r.net_base_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (view === "realized") {
    const d = data as FXRealizedData | null;
    const lines = byC(d?.lines ?? []);
    if (!d || lines.length === 0) return <FXEmpty />;
    return (
      <div className="space-y-3">
        <div className="flex gap-3 text-xs">
          <div className="flex-1 bg-ps-bg border border-ps-border rounded-lg px-3 py-2"><p className="text-ps-hint">Gain</p><p className="font-mono font-semibold text-money-in">{formatPaise(d.gain_paise)}</p></div>
          <div className="flex-1 bg-ps-bg border border-ps-border rounded-lg px-3 py-2"><p className="text-ps-hint">Loss</p><p className="font-mono font-semibold text-money-out">{formatPaise(d.loss_paise)}</p></div>
          <div className="flex-1 bg-ps-bg border border-ps-border rounded-lg px-3 py-2"><p className="text-ps-hint">Net</p><p className="font-mono font-semibold text-ps-ink">{fxDelta(d.net_paise)}</p></div>
        </div>
        <div className={wrap}>
          <table className="w-full text-xs">
            <thead><tr className="border-b border-ps-border text-ps-label bg-ps-bg"><th className={th}>Date</th><th className={th}>Document</th><th className={th}>Currency</th><th className={thr}>Settle rate</th><th className={thr}>Gain / (Loss)</th></tr></thead>
            <tbody className="divide-y divide-ps-border">
              {lines.map((l, i) => (
                <tr key={i} className="hover:bg-ps-bg">
                  <td className="px-3 py-2 text-ps-label">{formatDate(l.date)}</td>
                  <td className="px-3 py-2 text-ps-label">{(l.document_type ?? "").replace(/_/g, " ")}</td>
                  <td className="px-3 py-2"><CcyBadge code={l.currency} /></td>
                  <td className="px-3 py-2 text-right font-mono text-ps-label">{l.settlement_rate ?? "—"}</td>
                  <td className="px-3 py-2 text-right">{fxDelta(l.base_delta_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  if (view === "unrealized") {
    const d = data as FXUnrealizedData | null;
    const lines = byC(d?.lines ?? []);
    // THE ACTION SITS WITH THE REPORT THAT READS IT. `fx_revaluations` is
    // written by exactly one thing — the AS 11 revaluation — and until it had
    // a door this table was a structural nil for every client. An empty
    // report here now means "nothing has been revalued yet", which is a
    // different sentence from "there is nothing to revalue", and the panel is
    // what tells them apart.
    const panel = (
      <FxRevaluationPanel clientId={clientId} periodEnd={periodEnd} onPosted={onPosted} />
    );
    if (!d || lines.length === 0) return <div className="space-y-3">{panel}<FXEmpty /></div>;
    return (
      <div className="space-y-3">
      {panel}
      <div className={wrap}>
        <table className="w-full text-xs">
          <thead><tr className="border-b border-ps-border text-ps-label bg-ps-bg"><th className={th}>Period end</th><th className={th}>Currency</th><th className={th}>Item</th><th className={thr}>Closing rate</th><th className={thr}>Cumulative</th><th className={thr}>Runs</th></tr></thead>
          <tbody className="divide-y divide-ps-border">
            {lines.map((l, i) => (
              <tr key={i} className="hover:bg-ps-bg">
                <td className="px-3 py-2 text-ps-label">{formatDate(l.period_end)}</td>
                <td className="px-3 py-2"><CcyBadge code={l.currency} /></td>
                <td className="px-3 py-2 text-ps-label capitalize">{l.item_type}</td>
                <td className="px-3 py-2 text-right font-mono text-ps-label">{l.closing_rate ?? "—"}</td>
                <td className="px-3 py-2 text-right">{fxDelta(l.cumulative_delta_paise)}</td>
                <td className="px-3 py-2 text-right font-mono text-ps-hint">{l.runs}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      </div>
    );
  }

  if (view === "open") {
    const d = data as FXOpenData | null;
    const recv = byC(d?.receivables ?? []);
    const pay = byC(d?.payables ?? []);
    const banks = byC(d?.bank_accounts ?? []);
    if (!d || (recv.length === 0 && pay.length === 0 && banks.length === 0)) return <FXEmpty />;
    const docTable = (title: string, rows: FXOpenDoc[]) => rows.length === 0 ? null : (
      <div className="space-y-1">
        <p className="text-xs font-semibold text-ps-body">{title}</p>
        <div className={wrap}>
          <table className="w-full text-xs">
            <thead><tr className="border-b border-ps-border text-ps-label bg-ps-bg"><th className={th}>Document</th><th className={th}>Currency</th><th className={thr}>Rate</th><th className={thr}>Foreign outstanding</th><th className={thr}>Base (₹)</th></tr></thead>
            <tbody className="divide-y divide-ps-border">
              {rows.map((r, i) => (
                <tr key={i} className="hover:bg-ps-bg">
                  <td className="px-3 py-2 text-ps-label">{r.doc_no}{noteTag(r.document_type)}</td>
                  <td className="px-3 py-2"><CcyBadge code={r.currency} /></td>
                  <td className="px-3 py-2 text-right font-mono text-ps-label">{r.exchange_rate}</td>
                  <td className="px-3 py-2 text-right font-mono text-ps-body">{formatMoney(r.foreign_outstanding_minor, r.currency, r.minor_unit)}</td>
                  <td className="px-3 py-2 text-right font-mono text-ps-body">{formatPaise(r.base_outstanding_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
    return (
      <div className="space-y-4">
        {docTable("Receivables", recv)}
        {docTable("Payables", pay)}
        {banks.length > 0 && (
          <div className="space-y-1">
            <p className="text-xs font-semibold text-ps-body">Bank accounts</p>
            <div className={wrap}>
              <table className="w-full text-xs">
                <thead><tr className="border-b border-ps-border text-ps-label bg-ps-bg"><th className={th}>Account</th><th className={th}>Currency</th><th className={thr}>Foreign balance</th><th className={thr}>Base (₹)</th></tr></thead>
                <tbody className="divide-y divide-ps-border">
                  {banks.map((b, i) => (
                    <tr key={i} className="hover:bg-ps-bg">
                      <td className="px-3 py-2 text-ps-label">{b.name}</td>
                      <td className="px-3 py-2"><CcyBadge code={b.currency} /></td>
                      <td className="px-3 py-2 text-right font-mono text-ps-body">{formatMoney(b.foreign_balance_minor, b.currency, b.minor_unit)}</td>
                      <td className="px-3 py-2 text-right font-mono text-ps-body">{formatPaise(b.base_balance_paise)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    );
  }

  // Rate audit
  const d = data as FXAuditData | null;
  const docs = byC(d?.documents ?? []);
  if (!d || docs.length === 0) return <FXEmpty />;
  return (
    <div className="space-y-3">
      {d.overridden_count > 0 && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded px-3 py-2 text-xs text-state-attention">
          {d.overridden_count} document rate{d.overridden_count === 1 ? "" : "s"} manually overridden — review provenance below.
        </div>
      )}
      <div className={wrap}>
        <table className="w-full text-xs">
          <thead><tr className="border-b border-ps-border text-ps-label bg-ps-bg"><th className={th}>Date</th><th className={th}>Document</th><th className={th}>Currency</th><th className={thr}>Rate</th><th className={th}>Source</th><th className={th}>Overridden</th></tr></thead>
          <tbody className="divide-y divide-ps-border">
            {docs.map((r, i) => (
              <tr key={i} className="hover:bg-ps-bg">
                <td className="px-3 py-2 text-ps-label">{formatDate(r.date)}</td>
                <td className="px-3 py-2 text-ps-label">{r.document_no}{noteTag(r.document_type)}</td>
                <td className="px-3 py-2"><CcyBadge code={r.currency} /></td>
                <td className="px-3 py-2 text-right font-mono text-ps-body">{r.exchange_rate}</td>
                <td className="px-3 py-2 text-ps-label">{r.rate_source ? RATE_FROM[r.rate_source] ?? r.rate_source : "—"}</td>
                <td className="px-3 py-2">{r.rate_overridden ? <span className="text-state-attention font-medium">Yes</span> : <span className="text-ps-hint">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
