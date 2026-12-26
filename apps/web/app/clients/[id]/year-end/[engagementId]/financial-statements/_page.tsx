"use client";

import { Fragment, useEffect, useState, useCallback } from "react";
import { RefreshCw, Camera, ChevronDown, ChevronRight } from "lucide-react";
import { yearEndApi, type FinancialStatementVersion, type FinancialStatementSnapshotData, type RoundedPeriod } from "@/lib/api/yearEnd";
import { StatementSkeleton, LoadingRegion } from "@/components/ui/skeleton";
import { useEngagementId } from "../_engagementId";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { useClientEntityType } from "@/lib/clients/useClientEntityType";
import { usesScheduleIII } from "@/lib/entityObligations";
import { formatDate } from "@/lib/dates/format";
import { objectOrNull } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { EarningsPerShare } from "@/components/accounting/EarningsPerShare";
import { DivisionIiBalanceSheet, DivisionIiNotes, DivisionIiProfitAndLoss } from "@/components/accounting/DivisionIiStatement";

/**
 * A STATEMENT THE PAGE CAN DRAW, OR NONE (POST-A-360). The page reads `balance_sheet.total_assets_paise`, `comparatives.balance_sheet`
 * and `rounding.current.balance_sheet` off a root it had only tested for being there, so `{}` (or a snapshot whose rounding block has
 * no current period) threw on the read, and a missing balance sheet showed totals of nil. Each section the page reads is checked here,
 * where the answer is loaded; a statement that fails is no statement and the page says it could not read it.
 */
function drawableStatement(data: unknown): FinancialStatementSnapshotData | null {
  const d = objectOrNull<FinancialStatementSnapshotData>(data);
  if (!d || !objectOrNull(d.balance_sheet) || !objectOrNull(d.profit_loss)) return null;
  if (d.comparatives != null && (!objectOrNull(d.comparatives) || !objectOrNull(d.comparatives.balance_sheet)
                                  || !objectOrNull(d.comparatives.profit_loss))) return null;
  if (d.rounding != null) {
    const r = objectOrNull<NonNullable<FinancialStatementSnapshotData["rounding"]>>(d.rounding);
    if (!r || !objectOrNull(r.current) || !objectOrNull(r.current.balance_sheet)) return null;
    if (r.comparative != null && (!objectOrNull(r.comparative) || !objectOrNull(r.comparative.balance_sheet))) return null;
  }
  return d;
}

const UNREADABLE = "The statements came back in a shape this screen cannot read, so no figure is shown. Reload to try again.";

/** Format a figure already rounded to a Schedule III para 4 unit. Whole units,
 *  so no decimals and no division — dividing by 100 here would silently
 *  restate every figure on the page by two orders of magnitude. */
function fmtUnit(value: number): string {
  if (value === 0) return "—";
  const abs = Math.abs(value);
  return (
    (value < 0 ? "(" : "") +
    new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(abs) +
    (value < 0 ? ")" : "")
  );
}

/** Format paise → ₹ Indian number format (Companies Act §128: accounts in INR) */
function fmt(paise: number): string {
  if (paise === 0) return "—";
  const abs = Math.abs(paise);
  return (
    (paise < 0 ? "(" : "") +
    "₹" +
    new Intl.NumberFormat("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(abs / 100) +
    (paise < 0 ? ")" : "")
  );
}

type FinTab = "balance_sheet" | "profit_loss";

/** One of the two parts of Trade payables. null is not known, and the note under the statement says why. */
interface LinePart { name: string; amount: number | null; previous: number | null }

// Schedule III BS group type
interface BSGroup {
  label: string;
  // previous_paise is undefined when there is no preceding period — the first
  // statements after incorporation, which Schedule III General Instructions
  // para 5 excepts from the comparatives requirement. Zero would assert a
  // preceding period that existed and was nil, which is a different claim.
  items: { name: string; amount_paise: number; previous_paise?: number; parts?: LinePart[] }[];
  total_paise: number;
  previous_total_paise?: number;
}

interface PLLine {
  label: string;
  amount_paise: number;
  previous_paise?: number;
  is_subtotal?: boolean;
  is_total?: boolean;
  is_negative?: boolean;
  is_header?: boolean;
}

// ── Schedule III line-code -> group/label mapping ──────────────────────────
// generate_financial_statements() (services/year_end_financial_service.py)
// returns flat {line_code: amount_paise} dicts in Companies Act 2013,
// Schedule III order (BS_EQUITY_LIABILITY_LINES / BS_ASSET_LINES /
// PL_INCOME_LINES / PL_EXPENSE_LINES) — grouped and labelled here into the
// Schedule III, Part I headings for display.
const EQUITY_LIABILITY_GROUPS: { label: string; lines: [string, string][] }[] = [
  { label: "Shareholders' Funds", lines: [
    ["share_capital", "Share capital"],
    ["reserves_and_surplus", "Reserves and surplus"],
    ["share_warrants", "Money received against share warrants"],
  ] },
  { label: "Share Application Money", lines: [
    ["share_application_money", "Share application money pending allotment"],
  ] },
  { label: "Non-Current Liabilities", lines: [
    ["long_term_borrowings", "Long-term borrowings"],
    ["deferred_tax_liabilities", "Deferred tax liabilities (Net)"],
    ["other_long_term_liabilities", "Other Long-term liabilities"],
    ["long_term_provisions", "Long-term provisions"],
  ] },
  { label: "Current Liabilities", lines: [
    ["short_term_borrowings", "Short-term borrowings"],
    ["trade_payables", "Trade payables"],
    ["other_current_liabilities", "Other current liabilities"],
    ["short_term_provisions", "Short-term provisions"],
  ] },
];

// apex-payroll-yearend-13: the heading above and its "share_capital" line were
// hardcoded to the CORPORATE captions — "Shareholders' Funds" / "Share
// Capital" — although `usesScheduleIII` was imported into this file the whole
// time and used only to switch the footnote sentence at the bottom of the
// page, never the group/line captions actually printed on the statement.
// Schedule III reaches a company through Companies Act 2013 §129(1), which
// speaks of "a company", so a Proprietorship's real capital balance rendered
// under a caption that presupposes shares nobody issued.
//
// Keyed the same way lib/entityObligations.ts's own (private) `key()`
// normalises `clients.entity_type` — trimmed, lower-cased, whitespace
// collapsed — restated rather than reaching into that module's internals.
function entityCaptionKey(entityType: string | null | undefined): string {
  return String(entityType ?? "").trim().toLowerCase().replace(/[\s_]+/g, " ");
}

/** Proprietorship -> "Proprietor's Capital" / "Capital Account"; Partnership
 *  and LLP -> "Partners' Capital" — the three entity types this finding
 *  named. Company (Private/Public Limited) keeps the existing captions below,
 *  which is also what an unlisted entity type (Individual, Trust, Society)
 *  falls back to: this fix is scoped to the three the finding named, not a
 *  full non-corporate capital taxonomy, and a caption picked from memory for
 *  the other three would be exactly the guess CLAUDE.md's "never guess, name
 *  the gap" rule refuses elsewhere in this codebase. */
const CAPITAL_CAPTION_BY_ENTITY: Record<string, { heading: string; line: string }> = {
  "proprietorship": { heading: "Proprietor's Capital", line: "Capital Account" },
  "partnership": { heading: "Partners' Capital", line: "Capital Account" },
  "llp": { heading: "Partners' Capital", line: "Capital Account" },
  "limited liability partnership": { heading: "Partners' Capital", line: "Capital Account" },
};

/** EQUITY_LIABILITY_GROUPS with its first heading and "share_capital" line
 *  swapped for the entity's own capital caption — the corporate wording
 *  (unchanged) where no mapping is recorded. Only the LABELS move; the line
 *  codes, and therefore which ledger figure fills each row, are exactly
 *  EQUITY_LIABILITY_GROUPS' own. */
function equityLiabilityGroupsFor(
  entityType: string | null | undefined,
): { label: string; lines: [string, string][] }[] {
  const caption = CAPITAL_CAPTION_BY_ENTITY[entityCaptionKey(entityType)];
  if (!caption) return EQUITY_LIABILITY_GROUPS;
  const [shareholdersFunds, ...rest] = EQUITY_LIABILITY_GROUPS;
  return [
    {
      label: caption.heading,
      lines: shareholdersFunds.lines.map(([code, label]) =>
        code === "share_capital" ? [code, caption.line] : [code, label]),
    },
    ...rest,
  ];
}

const ASSET_GROUPS: { label: string; lines: [string, string][] }[] = [
  { label: "Non-Current Assets", lines: [
    ["tangible_assets", "Property, Plant and Equipment"],
    ["intangible_assets", "Intangible assets"],
    ["capital_wip", "Capital work-in-progress"],
    ["intangible_assets_under_development", "Intangible assets under development"],
    ["long_term_investments", "Non-current investments"],
    ["deferred_tax_assets", "Deferred tax assets (net)"],
    ["long_term_loans_and_advances", "Long-term loans and advances"],
    ["other_non_current_assets", "Other non-current assets"],
  ] },
  { label: "Current Assets", lines: [
    ["current_investments", "Current investments"],
    ["inventories", "Inventories"],
    ["trade_receivables", "Trade receivables"],
    ["cash_and_bank", "Cash and cash equivalents"],
    ["short_term_loans_and_advances", "Short-term loans and advances"],
    ["other_current_assets", "Other current assets"],
  ] },
];

const PL_INCOME_LABELS: [string, string][] = [
  ["revenue_from_operations", "Revenue from operations"],
  ["other_income", "Other income"],
];

const PL_EXPENSE_LABELS: [string, string][] = [
  ["cost_of_materials_consumed", "Cost of materials consumed"],
  ["purchases_of_stock_in_trade", "Purchases of Stock-in-Trade"],
  ["changes_in_inventories", "Changes in inventories of finished goods, work-in-progress and Stock-in-Trade"],
  ["employee_benefit_expense", "Employee benefits expense"],
  ["finance_costs", "Finance costs"],
  ["depreciation_and_amortisation", "Depreciation and amortisation expense"],
  ["other_expenses", "Other expenses"],
];

/** The money a company takes for shares it has not issued yet. Drawn only where a year holds some: no other kind of client can have
 *  any, and most companies have none. The PDF does the same (year_end_pdf_service). */
const ONLY_WHERE_HELD = new Set(["share_warrants", "share_application_money"]);

function mapBSGroups(
  groups: { label: string; lines: [string, string][] }[],
  data: Record<string, number> | undefined,
  prev?: Record<string, number>,
  payables?: LinePart[],
): BSGroup[] {
  if (!data) return [];
  const drawn = (code: string) => !ONLY_WHERE_HELD.has(code) || !!data[code] || !!prev?.[code];
  return groups.filter(({ lines }) => lines.some(([code]) => drawn(code))).map(({ label, lines }) => {
    const items = lines.filter(([code]) => drawn(code)).map(([code, name]) => ({
      name,
      amount_paise: data[code] ?? 0,
      previous_paise: prev ? (prev[code] ?? 0) : undefined,
      parts: code === "trade_payables" ? payables : undefined,
    }));
    return {
      label,
      items,
      total_paise: items.reduce((s, i) => s + i.amount_paise, 0),
      previous_total_paise: prev
        ? items.reduce((s, i) => s + (i.previous_paise ?? 0), 0)
        : undefined,
    };
  });
}

/** Trade payables' two parts in the unit the statement is printed in, as the server worked them out. */
function payablesParts(data: FinancialStatementSnapshotData | null | undefined, inUnits: boolean): LinePart[] | undefined {
  const split = data?.trade_payables_split;
  if (!split) return undefined;
  const pair = (year: "current" | "comparative"): [number | null, number | null] => {
    const units = split.rounded?.[year];
    const paise = split[year];
    return inUnits ? [units?.msme ?? null, units?.others ?? null] : [paise?.msme_paise ?? null, paise?.others_paise ?? null];
  };
  const now = pair("current"), before = pair("comparative");
  return split.labels.map((name, i) => ({ name, amount: now[i], previous: before[i] }));
}

/** Part II, V and VI: the profit before exceptional items, and the items. A snapshot taken before the statements held them has neither. */
function exceptionalRows(before: number | undefined, items: number | undefined, prev?: [number | undefined, number | undefined]): PLLine[] {
  if (before === undefined || items === undefined) return [];
  return [
    { label: "Profit before exceptional items and tax", amount_paise: before, is_subtotal: true, previous_paise: prev && (prev[0] ?? 0) },
    { label: "Exceptional items", amount_paise: items, previous_paise: prev && (prev[1] ?? 0) },
  ];
}

function mapRoundedProfitLoss(
  pl: RoundedPeriod["profit_loss"],
  prev?: RoundedPeriod["profit_loss"],
): PLLine[] {
  const p = (v: number) => (prev ? v : undefined);
  return [
    { label: "I. Income", amount_paise: 0, is_header: true },
    ...PL_INCOME_LABELS.map(([code, name]) => ({
      label: name, amount_paise: pl.income[code] ?? 0,
      previous_paise: p(prev?.income[code] ?? 0),
    })),
    { label: "Total Income", amount_paise: pl.total_income, is_subtotal: true,
      previous_paise: p(prev?.total_income ?? 0) },
    { label: "II. Expenses", amount_paise: 0, is_header: true },
    ...PL_EXPENSE_LABELS.map(([code, name]) => ({
      label: name, amount_paise: pl.expenses[code] ?? 0,
      previous_paise: p(prev?.expenses[code] ?? 0),
    })),
    { label: "Total Expenses", amount_paise: pl.total_expense, is_subtotal: true,
      previous_paise: p(prev?.total_expense ?? 0) },
    ...exceptionalRows(pl.profit_before_exceptional, pl.exceptional_items, prev && [prev.profit_before_exceptional, prev.exceptional_items]),
    { label: "Profit before tax", amount_paise: pl.profit_before_tax, is_subtotal: true,
      previous_paise: p(prev?.profit_before_tax ?? 0) },
    { label: "Tax expense", amount_paise: pl.tax_expense,
      previous_paise: p(prev?.tax_expense ?? 0) },
    { label: "Profit After Tax", amount_paise: pl.profit_after_tax, is_subtotal: true,
      previous_paise: p(prev?.profit_after_tax ?? 0) },
  ];
}

function mapProfitLossLines(
  pl: FinancialStatementSnapshotData["profit_loss"] | undefined,
  prev?: FinancialStatementSnapshotData["profit_loss"],
): PLLine[] {
  if (!pl) return [];
  const total = (o: Record<string, number>) => Object.values(o).reduce((s, v) => s + v, 0);
  const totalIncome = pl.total_income_paise ?? total(pl.income);
  const totalExpense = pl.total_expense_paise ?? total(pl.expenses);
  const p = (v: number) => (prev ? v : undefined);
  return [
    { label: "I. Income", amount_paise: 0, is_header: true },
    ...PL_INCOME_LABELS.map(([code, name]) => ({
      label: name, amount_paise: pl.income[code] ?? 0,
      previous_paise: p(prev?.income[code] ?? 0),
    })),
    { label: "Total Income", amount_paise: totalIncome, is_subtotal: true,
      previous_paise: p(prev ? (prev.total_income_paise ?? total(prev.income)) : 0) },
    { label: "II. Expenses", amount_paise: 0, is_header: true },
    ...PL_EXPENSE_LABELS.map(([code, name]) => ({
      label: name, amount_paise: pl.expenses[code] ?? 0,
      previous_paise: p(prev?.expenses[code] ?? 0),
    })),
    { label: "Total Expenses", amount_paise: totalExpense, is_subtotal: true,
      previous_paise: p(prev ? (prev.total_expense_paise ?? total(prev.expenses)) : 0) },
    ...exceptionalRows(pl.profit_before_exceptional_paise, pl.exceptional_items_paise,
                       prev && [prev.profit_before_exceptional_paise, prev.exceptional_items_paise]),
    { label: "Profit before tax", amount_paise: pl.profit_before_tax_paise, is_subtotal: true,
      previous_paise: p(prev?.profit_before_tax_paise ?? 0) },
    { label: "Tax expense", amount_paise: pl.tax_expense_paise,
      previous_paise: p(prev?.tax_expense_paise ?? 0) },
    { label: "Profit After Tax (for the period)", amount_paise: pl.profit_after_tax_paise, is_total: true,
      previous_paise: p(prev?.profit_after_tax_paise ?? 0) },
  ];
}

export default function FinancialStatementsPage() {
  // window.location, not useParams(): on the deployed static export every
  // dynamic segment is "_placeholder" (see ../_engagementId.ts).
  const engagementId = useEngagementId();
  const { clientId } = useClientNav();
  const entity = useClientEntityType(clientId);

  const [tab, setTab] = useState<FinTab>("balance_sheet");
  const [liveData, setLiveData] = useState<FinancialStatementSnapshotData | null>(null);
  const [versions, setVersions] = useState<FinancialStatementVersion[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState<string>("live");
  // versions() intentionally omits statement_data — a selected historical
  // version's Balance Sheet/P&L is fetched on demand and cached here,
  // keyed by version id so switching back to an already-fetched version
  // doesn't refetch.
  const [versionData, setVersionData] = useState<Record<string, FinancialStatementSnapshotData>>({});
  const [loading, setLoading] = useState(true);
  const [loadingVersion, setLoadingVersion] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [snapshotting, setSnapshotting] = useState(false);
  const [snapshotMsg, setSnapshotMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [liveRes, verRes] = await Promise.all([
        yearEndApi.financialStatements.getLive(engagementId),
        yearEndApi.financialStatements.versions(engagementId),
      ]);
      if (!liveRes.success) throw new Error(liveRes.error ?? "Failed to load statements");
      const live = drawableStatement(liveRes.data);
      if (!live) throw new Error(UNREADABLE);
      setLiveData(live);
      setVersions(verRes.data ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [engagementId]);

  useEffect(() => { load(); }, [load]);

  // Fetch the selected historical version's statement_data the first time
  // it's picked (versions() never carries it — see the comment above).
  useEffect(() => {
    if (selectedVersionId === "live" || versionData[selectedVersionId]) return;
    let cancelled = false;
    (async () => {
      setLoadingVersion(true);
      try {
        const res = await yearEndApi.financialStatements.getVersion(engagementId, selectedVersionId);
        if (!res.success) throw new Error(res.error ?? "Failed to load version");
        const version = drawableStatement(objectOrNull<{ statement_data?: unknown }>(res.data)?.statement_data);
        if (!version) throw new Error(UNREADABLE);
        if (!cancelled) setVersionData((prev) => ({ ...prev, [selectedVersionId]: version }));
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load version");
      } finally {
        if (!cancelled) setLoadingVersion(false);
      }
    })();
    return () => { cancelled = true; };
  }, [engagementId, selectedVersionId, versionData]);

  async function handleSnapshot() {
    setSnapshotting(true);
    setSnapshotMsg(null);
    try {
      const res = await yearEndApi.financialStatements.createSnapshot(engagementId);
      if (!res.success) throw new Error(res.error ?? "Failed to create snapshot");
      const { statement_data, ...versionRow } = res.data;
      setVersions((prev) => [versionRow, ...prev]);
      // The snapshot exists whatever shape its figures came back in; a statement this page cannot draw is not kept, so selecting the
      // version reads it again rather than drawing nil totals.
      const snapshot = drawableStatement(statement_data);
      if (snapshot) setVersionData((prev) => ({ ...prev, [versionRow.id]: snapshot }));
      setSelectedVersionId(versionRow.id);
      setSnapshotMsg(`Version ${versionRow.version_number} snapshot created.`);
    } catch (err) {
      setSnapshotMsg(err instanceof Error ? err.message : "Snapshot failed");
    } finally {
      setSnapshotting(false);
    }
  }

  // Determine which data to display
  const activeData = selectedVersionId === "live" ? liveData : versionData[selectedVersionId] ?? null;

  const comp = activeData?.comparatives ?? null;

  // Schedule III General Instructions para 4: the statements are presented in
  // a rounded unit, chosen from a set the statute fixes by total income, and
  // rounding has been mandatory since 1 April 2021. The backend strikes those
  // figures once — the same ones the PDF prints — so the page and the signed
  // document cannot disagree.
  //
  // A snapshot taken before rounding existed has no block; it keeps the old
  // rupee presentation rather than failing to open.
  const rounding = activeData?.rounding ?? null;
  const money = rounding ? fmtUnit : fmt;
  const amountHeader = rounding ? rounding.label : "Amount (₹)";
  const divisionIi = activeData?.division_ii ?? null;
  const drawFigure = (figure: number | null | undefined) => (figure === null || figure === undefined ? "" : money(figure));
  const previousHeader = rounding ? `Previous year (${rounding.label})` : "Previous year (₹)";

  const bsSource = rounding ? rounding.current.balance_sheet : activeData?.balance_sheet;
  const compBsSource = rounding
    ? (rounding.comparative?.balance_sheet ?? undefined)
    : comp?.balance_sheet;
  // apex-payroll-yearend-13: the entity's own capital caption, selected
  // BEFORE the group/label mapping rather than the hardcoded corporate one —
  // see equityLiabilityGroupsFor.
  const bs = mapBSGroups(equityLiabilityGroupsFor(entity.entityType),
                         bsSource?.equity_and_liabilities,
                         compBsSource?.equity_and_liabilities,
                         payablesParts(activeData, !!rounding));
  const assets = mapBSGroups(ASSET_GROUPS, bsSource?.assets, compBsSource?.assets);
  const totalEL = rounding
    ? rounding.current.balance_sheet.total_equity_and_liabilities
    : activeData?.balance_sheet.total_equity_and_liabilities_paise ?? 0;
  const totalAssets = rounding
    ? rounding.current.balance_sheet.total_assets
    : activeData?.balance_sheet.total_assets_paise ?? 0;

  const pl = rounding
    ? mapRoundedProfitLoss(rounding.current.profit_loss,
                           rounding.comparative?.profit_loss)
    : mapProfitLossLines(activeData?.profit_loss, comp?.profit_loss);

  const isBalanced = activeData?.balance_sheet.is_balanced ?? false;

  if (loading) {
    return (
      <div className="p-4 sm:p-6 space-y-4 max-w-4xl mx-auto">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <StatementSkeleton sections={3} rowsPerSection={3} />
          <StatementSkeleton sections={2} rowsPerSection={4} />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-4 sm:p-6">
        <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-4 text-sm text-state-problem">
          {error}
          <button onClick={load} className="ml-3 underline text-xs">Retry</button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 space-y-4 max-w-4xl mx-auto">
      {/* Top bar */}
      <div className="flex items-center gap-3 flex-wrap">
        <button
          onClick={load}
          className="flex items-center gap-1.5 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label"
        >
          <RefreshCw size={12} /> Refresh from Ledger
        </button>
        <Button variant="plain" size="none"
          onClick={handleSnapshot}
          disabled={snapshotting}
          className="flex items-center gap-1.5 text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50"
        >
          {snapshotting ? <RefreshCw size={12} className="animate-spin" /> : <Camera size={12} />}
          Create Snapshot
        </Button>

        {/* Version selector */}
        {versions.length > 0 && (
          <select aria-label="Version of the financial statements"
            value={selectedVersionId}
            onChange={(e) => setSelectedVersionId(e.target.value)}
            className="text-xs border border-ps-border rounded-lg px-2 py-1.5 focus:outline-none focus:ring-2 focus:ring-brand"
          >
            <option value="live">Live (Current)</option>
            {versions.map((v) => (
              <option key={v.id} value={v.id}>
                Version {v.version_number} — {formatDate(v.created_at)}
              </option>
            ))}
          </select>
        )}

        {/* Balance indicator */}
        <span className={`text-xs font-semibold px-2 py-1 rounded-lg ${isBalanced ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
          {isBalanced ? "✓ Balanced" : "✗ Not Balanced"}
        </span>

        {loadingVersion && (
          <LoadingRegion label="Loading the version" className="basis-full">
            <span className="flex items-center gap-1.5 text-xs text-ps-hint">
              <RefreshCw size={11} className="animate-spin" /> Loading version…
            </span>
          </LoadingRegion>
        )}
      </div>

      {snapshotMsg && (
        <div className="bg-brand-surface border border-brand-light rounded-lg px-4 py-2 text-xs text-ps-body">
          {snapshotMsg}
        </div>
      )}

      {/* Tabs */}
      <div className="flex gap-0.5 bg-ps-muted rounded-lg p-1 w-fit">
        {(["balance_sheet", "profit_loss"] as FinTab[]).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${
              tab === t ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"
            }`}
          >
            {t === "balance_sheet" ? "Balance Sheet" : "Profit & Loss"}
          </button>
        ))}
      </div>

      {divisionIi && (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm overflow-hidden pb-4">
          <p className="px-4 py-3 text-xs text-ps-label">Companies Act 2013, Schedule III, Division II (Ind AS). Figures: {amountHeader}.</p>
          {tab === "balance_sheet"
            ? <DivisionIiBalanceSheet doc={divisionIi} draw={drawFigure} current="This year" prior="Previous year" />
            : <DivisionIiProfitAndLoss doc={divisionIi} draw={drawFigure} current="This year" prior="Previous year" />}
          <div className="px-4 pt-2"><DivisionIiNotes doc={divisionIi} /></div>
        </div>
      )}
      {!divisionIi && tab === "balance_sheet" && (
        <BalanceSheetView equityLiabilities={bs} assets={assets}
          totalEL={totalEL} totalAssets={totalAssets}
          previousTotalEL={rounding
            ? rounding.comparative?.balance_sheet.total_equity_and_liabilities
            : comp?.balance_sheet.total_equity_and_liabilities_paise}
          previousTotalAssets={rounding
            ? rounding.comparative?.balance_sheet.total_assets
            : comp?.balance_sheet.total_assets_paise}
          money={money} amountHeader={amountHeader} previousHeader={previousHeader} />
      )}
      {!divisionIi && tab === "balance_sheet" && (activeData?.trade_payables_split?.notes ?? []).map((note) => (
        <p key={note} className="text-2xs text-ps-label">Trade payables: {note}</p>
      ))}
      {tab === "profit_loss" && (
        <>
          {/* ACC-23's real residue. The engine has computed `closing_entry_dates`
              all along and nothing rendered it — it appeared in this app only as
              a type declaration in lib/api/yearEnd.ts.

              It matters on exactly the screen it was missing from. A CA who
              posts their own closing entry dates it at the year end, so it falls
              INSIDE this year's P&L window and cancels the revenue and expenses
              it closes: the statement below then reads nil while the Balance
              Sheet stays correct, and nothing else says why. The figures are not
              wrong — the balance sheet is self-correcting, which is why
              year_end_financial_service reports the dates rather than netting
              the entry out — but a nil P&L with no explanation is the kind of
              thing a reader assumes is a bug in the software rather than an
              entry in the books. */}
          {(activeData?.closing_entry_dates?.length ?? 0) > 0 && (
            <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3 text-xs text-state-attention">
              <p className="font-semibold">
                This year already carries a closing entry
                {(activeData?.closing_entry_dates?.length ?? 0) > 1 ? " on each of these dates" : ""}:{" "}
                {activeData?.closing_entry_dates?.join(", ")}
              </p>
              <p className="mt-1 leading-relaxed">
                An entry that closes Profit &amp; Loss accounts into equity is dated at the year
                end, so it sits inside this period and cancels the income and expenses it closes.
                The figures below will read nil or near nil because of it. The Balance Sheet is
                unaffected — the close moves the same amount out of the year&apos;s result and into
                equity. Nothing here needs correcting; read the P&amp;L for a period ending the day
                before the closing entry if you want the year&apos;s trading result.
              </p>
            </div>
          )}
          {!divisionIi && <ProfitLossView lines={pl} money={money}
            amountHeader={amountHeader} previousHeader={previousHeader} />}
          {/* In rupees and paise whatever unit the statement is in. A version taken earlier is drawn as it was taken. */}
          {activeData?.earnings_per_share && (
            <EarningsPerShare block={activeData.earnings_per_share} showPrior={!!comp} clientId={clientId ?? undefined}
              onSaved={selectedVersionId === "live" ? load : undefined} />
          )}
        </>
      )}

      <p className="text-3xs text-ps-hint">
        {/* Printed against the actual numbers, so the claim has to be true of
            THIS client: Schedule III reaches financial statements through
            Companies Act 2013 §129(1), which speaks of "a company". Asserting
            it under a proprietorship's balance sheet states a format that does
            not bind it. Same predicate as the landing subtitle and the export
            card — one rule, every place it is claimed. */}
        {usesScheduleIII(entity.entityType)
          ? "All values derived from the General Ledger. Companies Act 2013, Schedule III."
          : "All values derived from the General Ledger."}
      </p>
    </div>
  );
}

// ── Balance Sheet (Schedule III, Part I) ──────────────────────────────────

function BalanceSheetView({
  equityLiabilities,
  assets,
  totalEL,
  totalAssets,
  previousTotalEL,
  previousTotalAssets,
  money,
  amountHeader,
  previousHeader,
}: {
  equityLiabilities: BSGroup[];
  assets: BSGroup[];
  totalEL: number;
  totalAssets: number;
  previousTotalEL?: number;
  previousTotalAssets?: number;
  // Threaded down rather than reached for globally, so the whole statement is
  // rendered in ONE unit — Schedule III General Instructions para 4's proviso
  // requires the unit to be used uniformly, and a table whose totals were
  // formatted differently from its lines would breach it silently.
  money: (v: number) => string;
  amountHeader: string;
  previousHeader: string;
}) {
  // Undefined means no preceding period — the first statements after
  // incorporation, which Schedule III General Instructions para 5 excepts.
  const hasPrevious = previousTotalEL !== undefined;
  if (!equityLiabilities.length && !assets.length) {
    return (
      <div className="bg-white rounded-xl border border-ps-border shadow-sm">
        <EmptyState
          className="py-12"
          title="No statement lines yet"
          description="Press Refresh from Ledger above to build this statement from the client's posted balances for the year."
        />
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
      {/* Equity & Liabilities */}
      <StatementCard title="I. Equity & Liabilities" groups={equityLiabilities}
        grandTotal={totalEL} hasPrevious={hasPrevious} previousGrandTotal={previousTotalEL}
        money={money} amountHeader={amountHeader} previousHeader={previousHeader} />
      {/* Assets */}
      <StatementCard title="II. Assets" groups={assets}
        grandTotal={totalAssets} hasPrevious={hasPrevious} previousGrandTotal={previousTotalAssets}
        money={money} amountHeader={amountHeader} previousHeader={previousHeader} />
    </div>
  );
}

function StatementCard({
  title,
  groups,
  grandTotal,
  hasPrevious,
  previousGrandTotal,
  money,
  amountHeader,
  previousHeader,
}: {
  title: string;
  groups: BSGroup[];
  grandTotal: number;
  hasPrevious: boolean;
  previousGrandTotal?: number;
  money: (v: number) => string;
  amountHeader: string;
  previousHeader: string;
}) {
  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-2 sm:px-4 py-3 bg-ps-bg border-b border-ps-border">
        <p className="text-3xs font-bold text-ps-label uppercase tracking-wide">{title}</p>
      </div>
      <div className="overflow-x-auto"><table className="w-full text-xs">
        <thead>
          <tr className="border-b border-ps-border text-ps-label text-3xs bg-ps-bg">
            <th className="px-2 sm:px-4 py-2 text-left font-semibold">Particulars</th>
            <th className="px-2 sm:px-4 py-2 text-right font-semibold">{amountHeader}</th>
            {hasPrevious && (
              <th className="px-2 sm:px-4 py-2 text-right font-semibold">{previousHeader}</th>
            )}
          </tr>
        </thead>
        <tbody>
          {groups.map((group, gi) => (
            <GroupRows key={gi} group={group} hasPrevious={hasPrevious} money={money} />
          ))}
          <tr className="border-t-2 border-ps-border font-bold bg-ps-bg">
            <td className="px-2 sm:px-4 py-2.5 text-ps-ink text-sm">Total</td>
            <td className="px-2 sm:px-4 py-2.5 text-right font-mono text-ps-ink text-sm">{money(grandTotal)}</td>
            {hasPrevious && (
              <td className="px-2 sm:px-4 py-2.5 text-right font-mono text-ps-label text-sm">
                {money(previousGrandTotal ?? 0)}
              </td>
            )}
          </tr>
        </tbody>
      </table></div>
    </div>
  );
}

function GroupRows({ group, hasPrevious, money }:
    { group: BSGroup; hasPrevious: boolean; money: (v: number) => string }) {
  const [open, setOpen] = useState(true);
  return (
    <>
      <tr
        className="cursor-pointer hover:bg-ps-bg border-t border-ps-border"
        onClick={() => setOpen((o) => !o)}
      >
        <td className="px-2 sm:px-4 py-2 font-semibold text-ps-body flex items-center gap-1">
          {open ? <ChevronDown size={10} /> : <ChevronRight size={10} />}
          {group.label}
        </td>
        <td className="px-2 sm:px-4 py-2 text-right font-mono font-semibold text-ps-body">
          {money(group.total_paise)}
        </td>
        {hasPrevious && (
          <td className="px-2 sm:px-4 py-2 text-right font-mono font-semibold text-ps-label">
            {money(group.previous_total_paise ?? 0)}
          </td>
        )}
      </tr>
      {open && group.items.map((item, i) => (
        <Fragment key={i}>
          <tr className="text-ps-hint">
            <td className="px-2 sm:px-4 py-1.5 pl-4 sm:pl-8">{item.name}</td>
            <td className="px-2 sm:px-4 py-1.5 text-right font-mono">{money(item.amount_paise)}</td>
            {hasPrevious && (
              <td className="px-2 sm:px-4 py-1.5 text-right font-mono">{money(item.previous_paise ?? 0)}</td>
            )}
          </tr>
          {(item.parts ?? []).map((part) => (
            <Fragment key={part.name}>
              {/* The statute's own label is a sentence long, so it has the row to itself and the amounts sit under it. */}
              <tr className="text-ps-hint">
                <td colSpan={hasPrevious ? 3 : 2} className="px-2 sm:px-4 pt-1 pl-6 sm:pl-12 text-2xs"><div>{part.name}</div></td>
              </tr>
              <tr className="text-ps-hint">
                <td />
                <td className="px-2 sm:px-4 pb-1 text-right font-mono text-2xs whitespace-nowrap">{part.amount === null ? "Not known" : money(part.amount)}</td>
                {hasPrevious && (
                  <td className="px-2 sm:px-4 pb-1 text-right font-mono text-2xs whitespace-nowrap">{part.previous === null ? "Not known" : money(part.previous)}</td>
                )}
              </tr>
            </Fragment>
          ))}
        </Fragment>
      ))}
    </>
  );
}

// ── Profit & Loss (Schedule III, Part II) ─────────────────────────────────

function ProfitLossView({ lines, money, amountHeader, previousHeader }:
    { lines: PLLine[]; money: (v: number) => string;
      amountHeader: string; previousHeader: string }) {
  // Schedule III General Instructions para 5. Absent only for the first
  // statements after incorporation, which para 5 excepts.
  const hasPrevious = lines.some((l) => l.previous_paise !== undefined);
  if (!lines.length) {
    return (
      <div className="bg-white rounded-xl border border-ps-border shadow-sm">
        <EmptyState
          className="py-12"
          title="No statement lines yet"
          description="Press Refresh from Ledger above to build this statement from the client's posted balances for the year."
        />
      </div>
    );
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
        <p className="text-3xs font-bold text-ps-label uppercase tracking-wide">
          Statement of Profit &amp; Loss
        </p>
      </div>
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b border-ps-border text-ps-label text-3xs bg-ps-bg">
            <th className="px-5 py-2 text-left font-semibold">Particulars</th>
            <th className="px-4 py-2 text-right font-semibold">{amountHeader}</th>
            {hasPrevious && (
              <th className="px-4 py-2 text-right font-semibold">{previousHeader}</th>
            )}
          </tr>
        </thead>
        <tbody>
          {lines.map((line, i) => {
            if (line.is_total) {
              return (
                <tr key={i} className={`border-t-2 border-ps-border font-bold ${(line.amount_paise ?? 0) >= 0 ? "bg-state-ready-surface" : "bg-state-problem-surface"}`}>
                  <td className="px-5 py-2.5 text-ps-ink text-sm">{line.label}</td>
                  <td className={`px-4 py-2.5 text-right font-mono text-sm ${(line.amount_paise ?? 0) >= 0 ? "text-state-ready" : "text-state-problem"}`}>
                    {money(line.amount_paise ?? 0)}
                  </td>
                  {hasPrevious && (
                    <td className="px-4 py-2.5 text-right font-mono text-sm text-ps-label">
                      {money(line.previous_paise ?? 0)}
                    </td>
                  )}
                </tr>
              );
            }
            if (line.is_subtotal) {
              return (
                <tr key={i} className="border-t border-ps-border font-semibold">
                  <td className="px-5 py-2 text-ps-ink">{line.label}</td>
                  <td className="px-4 py-2 text-right font-mono text-ps-ink">{money(line.amount_paise ?? 0)}</td>
                  {hasPrevious && (
                    <td className="px-4 py-2 text-right font-mono text-ps-label">
                      {money(line.previous_paise ?? 0)}
                    </td>
                  )}
                </tr>
              );
            }
            if (line.is_header) {
              // Section header
              return (
                <tr key={i} className="bg-ps-bg">
                  <td colSpan={hasPrevious ? 3 : 2} className="px-5 py-2 text-3xs font-semibold uppercase tracking-wide text-ps-body"><div>
                    {line.label}
                  </div></td>
                </tr>
              );
            }
            return (
              <tr key={i} className="hover:bg-ps-bg">
                <td className="px-5 py-2 text-ps-label pl-8">{line.label}</td>
                <td className="px-4 py-2 text-right font-mono text-ps-body">{money(line.amount_paise ?? 0)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
