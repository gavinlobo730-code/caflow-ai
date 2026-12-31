"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useJournalApprovalRule } from "@/lib/accounting/journalApprovalRule";
import { useEffect, useState, useCallback, useRef } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import { Plus } from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { DataTable } from "@/components/ui/data-table";
import { type Column, type FilterDef } from "@/lib/table/types";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { api } from "@/lib/api";
import { bankCountDecision, readingFromAnswer, unmatchedBankTile, type UnmatchedBankReading } from "@/lib/accounting/unmatchedBankTile";
import { figureText, netReading, reportReading, unreadReportsSentence, type FigureReading } from "@/lib/accounting/dashboardFigures";
import { usePermissions } from "@/lib/auth/AuthContext";
import { TableSkeleton, MetricCardSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { formatIstLabelled } from "@/lib/dates/formatIst";
import { formatDate } from "@/lib/dates/format";
import { fyDateRange } from "@/lib/accounting/statementShapes";
import { Callout } from "@/components/ui/callout";
import { useTabInView } from "@/lib/ui/tabInView";
import { Button } from "@/components/ui/button";
import { type Account, type JournalEntry, fmt } from "@/components/accounting/books/shared";
import { AddAccountModal } from "@/components/accounting/books/AccountModals";
import { JournalList } from "@/components/accounting/books/JournalList";
import { LedgerDrillDown } from "@/components/accounting/books/LedgerDrillDown";
import { useClientAccounts } from "@/components/accounting/books/useClientAccounts";
import { readAtText } from "@/lib/cache/readCache";
import { ACCOUNTING_TAB_REPORTS } from "@/lib/reports/clientReportDirectory";

// Each is loaded only when it is opened (POST-A-133): it was part of the page's first load, whichever of them a person came for.
const OpeningBalancesTab = dynamic(() => import("@/components/accounting/OpeningBalancesTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the opening balances"><SkeletonText lines={4} /></LoadingRegion>,
});
const AccountGroups = dynamic(() => import("@/components/accounting/AccountGroups").then((m) => m.AccountGroups), {
  loading: () => <TableSkeleton cols={4} rows={6} />,
});
const CostCentresTab = dynamic(() => import("@/components/accounting/CostCentresTab").then((m) => m.CostCentresTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the cost centres"><SkeletonText lines={4} /></LoadingRegion>,
});
const ConsolidatedAccounts = dynamic(() => import("@/components/accounting/consolidation/ConsolidatedAccounts").then((m) => m.ConsolidatedAccounts), {
  ssr: false, loading: () => <LoadingRegion label="Opening the consolidated accounts"><SkeletonText lines={4} /></LoadingRegion>,
});
const LoansAndDeposits = dynamic(() => import("@/components/accounting/LoansAndDeposits"), {
  ssr: false, loading: () => <LoadingRegion label="Opening loans and deposits"><SkeletonText lines={4} /></LoadingRegion>,
});
const RecurringJournals = dynamic(() => import("@/components/accounting/RecurringJournals"), {
  ssr: false, loading: () => <LoadingRegion label="Opening recurring journals"><SkeletonText lines={4} /></LoadingRegion>,
});

// ── Tab definitions ────────────────────────────────────────────────────────

type AccountingTab =
  | "dashboard"
  | "coa"
  | "journal"
  | "approvals"
  | "opening-balances"
  | "cost-centres"
  | "consolidated"
  | "loans"
  | "recurring";

// The tabs where the books are WORKED: the reports that were tabs here (the Day Book, the Trial Balance, the P & L, the
// Balance Sheet, the Cash Flow, Verify Books and Budget vs Actuals) open in Reports since 11-12-2026 (IST), the owner's
// decision that a report opens in Reports only, and an old address to one of them is sent there.
// `requires` is the permission a tab's own first read asks (POST-A-454), so nobody is offered a tab that refuses them.
const TABS: { id: AccountingTab; label: string; requires?: readonly [string, string] }[] = [
  { id: "dashboard",     label: "Dashboard" },
  { id: "coa",           label: "Accounts" },
  { id: "journal",       label: "Journal" },
  { id: "approvals",     label: "Approvals" },
  { id: "opening-balances", label: "Opening Balances" },
  // ACC-13. A TAB rather than a route (chosen while D10's redirect budget
  // bound, before 19-12-2026) — and it belongs here because a cost centre is
  // a dimension of the LEDGER, not a report of its own.
  { id: "cost-centres", label: "Cost Centres" },
  { id: "consolidated", label: "Consolidated Accounts" },
  // POST-A-678: two tools that were firm pages with a client picker. Each tab is that client's; the firm's lists across
  // clients stay at /accounting/loans and /accounting/recurring.
  { id: "loans", label: "Loans & FD" },
  { id: "recurring", label: "Recurring Journals" },
];

// ── Main Page ──────────────────────────────────────────────────────────────

export default function AccountingPage() {
  const { clientId } = useClientNav();
  // ONE financial year for this whole page, owned by this page.
  //
  // Every tab below scopes to a period, and until now that period came partly
  // from a selector in the client header and partly from each tab's own
  // PeriodPicker, whose "This Financial Year" was relative to the header's
  // choice. The header is gone; the pickers set this value directly, so the
  // year a CA picks on Trial Balance is the year Profit & Loss opens on.
  const [financialYear, setFinancialYear] = useState(getCurrentFinancialYear());
  const { can: tabsCan, resolved: tabsResolved } = usePermissions();
  // The tab lives in the URL, not only in state, so it survives leaving the
  // page and coming back — which the journal editor does on every save. Before
  // this, "Back to Journal" landed the CA on the Dashboard.
  const tabParams = useSearchParams();
  const tabRouter = useRouter();
  const urlTab = tabParams.get("tab");
  const [tab, setTabState] = useState<AccountingTab>(
    () => (TABS.some((t) => t.id === urlTab) ? (urlTab as AccountingTab) : "dashboard"));
  // Back/forward, and arriving from the editor, both change the URL without
  // going through setTab.
  //
  // Depending on `tab` here (as this once did) is the bug: `setTab` updates
  // `tab` SYNCHRONOUSLY on the next render, but `router.replace` updates
  // `useSearchParams()` ASYNCHRONOUSLY — so the render right after a click
  // sees the NEW `tab` next to the STILL-OLD `urlTab`, this effect reads that
  // as an external change and reverts `tab` back to `urlTab`, and then the
  // click's own state update re-advances it, remounting every tab component
  // (and every mounted tab's data fetches) two or three times per click.
  // `tabRef` tracks the tab this page itself last set, so the effect depends
  // on `urlTab` ALONE and reacts only to a genuinely external URL change
  // (back/forward, a deep link, returning from the editor) — never its own
  // pending `replace()`.
  const tabRef = useRef(tab);
  useEffect(() => { tabRef.current = tab; }, [tab]);
  useEffect(() => {
    if (urlTab && TABS.some((t) => t.id === urlTab) && urlTab !== tabRef.current) {
      setTabState(urlTab as AccountingTab);
    }
  }, [urlTab]);
  // The Reports tab is now the client's Reports page (POST-A-680), and the tabs that were reports open there (11-12-2026,
  // IST): an old link or bookmark to one goes to its report, with the basis it named.
  useEffect(() => {
    if (!urlTab || !clientId || clientId === "_placeholder") return;
    const report = urlTab === "reports" ? "export-share" : ACCOUNTING_TAB_REPORTS[urlTab];
    if (!report) return;
    const basis = tabParams.get("basis");
    tabRouter.replace(`/clients/${clientId}/reports?report=${report}${basis ? `&basis=${encodeURIComponent(basis)}` : ""}`);
  }, [urlTab, clientId, tabRouter, tabParams]);
  // On a phone the tab strip scrolls sideways: keep the open tab in view (POST-B-280).
  const tabStrip = useRef<HTMLDivElement>(null);
  useTabInView(tabStrip, tab);
  const setTab = useCallback((next: AccountingTab) => {
    setTabState(next);
    const params = new URLSearchParams(tabParams.toString());
    params.set("tab", next);
    tabRouter.replace(`?${params.toString()}`, { scroll: false });
  }, [tabParams, tabRouter]);
  // The chart of accounts, read by the one hook Reports also uses for a ledger drill-down. `accountsError` keeps "the
  // read failed" apart from "the client has no accounts".
  const { accounts, loading: accsLoading, error: accountsError, reload: loadAccounts, paintedFrom, refreshFailed, current: accountsCurrent } = useClientAccounts(clientId);
  // QuickBooks-style drill-down: set by clicking an account on the Chart of Accounts.
  const [drillDown, setDrillDown] = useState<{ accountId: string } | null>(null);
  const openDrillDown = useCallback((accountId: string) => setDrillDown({ accountId }), []);




  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Sub-tab bar */}
      <div ref={tabStrip} className="shrink-0 overflow-x-auto px-4 sm:px-6 pt-5 pb-0 print:hidden">
        <div className="flex gap-0.5 bg-ps-muted rounded-lg p-1 w-fit">
          {TABS.filter((t) => !t.requires || !tabsResolved || tabsCan(t.requires[0], t.requires[1])).map((t) => (
            <button
              key={t.id}
              data-active={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap ${
                tab === t.id ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 sm:px-6 pb-6 pt-4 min-h-0">
        {tab === "dashboard" && (
          <AccountingDashboard clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} accounts={accounts} onNavigate={setTab} />
        )}
        {tab === "coa" && (
          <ChartOrGroups clientId={clientId} startWithGroups={tabParams.get("view") === "groups"}><ChartOfAccounts clientId={clientId} accounts={accounts} loading={accsLoading} error={accountsError} onRefresh={loadAccounts} onDrillDown={openDrillDown}
            paintedFrom={paintedFrom} refreshFailed={refreshFailed} /></ChartOrGroups>
        )}
        {tab === "journal" && (
          <JournalList clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} />
        )}
        {tab === "approvals" && (
          <ApprovalQueue clientId={clientId} />
        )}
        {tab === "opening-balances" && (
          <OpeningBalancesTab clientId={clientId} />
        )}
        {tab === "cost-centres" && (
          <CostCentresTab clientId={clientId} financialYear={financialYear} />
        )}
        {tab === "consolidated" && <ConsolidatedAccounts clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} />}
        {tab === "loans" && <LoansAndDeposits clientId={clientId} />}
        {tab === "recurring" && <RecurringJournals clientId={clientId} />}
      </div>

      {drillDown && (
        <LedgerDrillDown
          accounts={accounts}
          accountsCurrent={accountsCurrent}
          clientId={clientId}
          financialYear={financialYear}
          initialAccountId={drillDown.accountId}
          onClose={() => setDrillDown(null)}
          onAccountUpdated={loadAccounts}
        />
      )}
    </div>
  );
}

// ── Accounting Dashboard ───────────────────────────────────────────────────

function AccountingDashboard({
  clientId, financialYear, onFinancialYearChange, accounts, onNavigate,
}: {
  clientId: string;
  financialYear: string;
  onFinancialYearChange: (fy: string) => void;
  accounts: Account[];
  onNavigate: (tab: AccountingTab) => void;
}) {
  // Bank moved to its own section, so this card navigates across routes rather
  // than switching a tab on this page.
  const router = useRouter();
  const [stats, setStats] = useState({
    revenue_paise: 0, expenses_paise: 0, cash_paise: 0,
    journal_count: 0,
  });
  // What each of the two report calls actually said (lib/accounting/dashboardFigures). `stats` keeps the figures; THIS says whether a
  // figure is one the report gave or the nothing a failed request leaves behind, which a tile prints as a dash and never as ₹0.
  const [readings, setReadings] = useState<{ revenue: FigureReading; expenses: FigureReading; cash: FigureReading }>({
    revenue: { kind: "unknown" }, expenses: { kind: "unknown" }, cash: { kind: "unknown" },
  });
  // The unmatched-bank count is its own reading with four states (see
  // lib/accounting/unmatchedBankTile). It comes from the server, behind
  // banking:read, because the bank tables answer a person whose Banking access is
  // blocked with zero rows (migration 524) and a count over zero visible rows would
  // print as "0 unmatched". The permission map only decides whether to ASK; the
  // server asks the person's access again on every request.
  const { can, resolved: permissionsResolved } = usePermissions();
  const bankDecision = bankCountDecision(permissionsResolved, can("banking", "read"));
  const [bankReading, setBankReading] = useState<UnmatchedBankReading>({ kind: "waiting" });
  const [recentEntries, setRecentEntries] = useState<JournalEntry[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "the fetch failed" from "this client genuinely has no
  // activity yet". Both used to render as ₹0 across every tile, which is the
  // worst possible way to be wrong on an accounting dashboard.
  const [loadFailed, setLoadFailed] = useState(false);

  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    async function load() {
      setLoading(true);
      setLoadFailed(false);
      const supabase = getSupabaseClient();
      const { start, end } = fyDateRange(financialYear);

      // Headline figures come from the SINGLE backend reporting engine — never
      // recomputed in the browser (Phase 3: frontend renders only).
      //
      // All five requests go out together. They used to be four sequential
      // steps — P&L + cash flow, then the unmatched-bank count, then recent
      // entries, then the FY journal count — and none of the last three needs
      // anything the others return, so the dashboard sat through four round
      // trips to paint one screen. This is the page a CA lands on first.
      //
      // The two report calls keep a .catch each, which is what the try/catch
      // that used to wrap only them gave them: a reporting engine that is
      // briefly unavailable lets the rest of the dashboard load. Merging them
      // into the shared Promise.all without that would have made an unrelated
      // P&L timeout blank the journal list too. The Supabase calls report
      // failure through `error` instead of rejecting, so they need no
      // equivalent — hence the explicit check below. What the catch gives back
      // is NOT a zero: it is "no answer", and the tiles for that report print a
      // dash and say so (POST-A-515 (d); the catch used to leave them at ₹0).
      let revenue = 0, expenses = 0, cash = 0;
      try {
        const [plRes, cfRes, recentRes, journalCount] = await Promise.all([
          api.accounting.profitLoss({ client_id: clientId, start_date: start, end_date: end }).catch(() => /* no answer: read as unknown by reportReading below, a dash and never a zero */ null),
          api.accounting.cashFlow({ client_id: clientId, start_date: start, end_date: end }).catch(() => /* no answer: read as unknown by reportReading below, a dash and never a zero */ null),
          // Recent journal entries
          supabase
            .from("journal_entries")
            .select("id, entry_date, reference_no, narration, entry_type, is_posted")
            .eq("client_id", clientId)
            .is("deleted_at", null)
            .order("created_at", { ascending: false })
            .limit(5),
          // Journal count for FY
          supabase
            .from("journal_entries")
            .select("id", { count: "exact", head: true })
            .eq("client_id", clientId)
            .eq("is_posted", true)
            .is("deleted_at", null)
            .gte("entry_date", start)
            .lte("entry_date", end),
        ]);

        // Cost of Goods Sold lives in its own section, separate from
        // operating_expenses (see PLApiData above) — must be added in or the
        // dashboard's headline "Expenses" stat undercounts the same way the
        // P&L tab did. Both totals must be present for the figure to be one.
        const revenueReading = reportReading(plRes, (d) => d.revenue?.total_paise);
        const expensesReading = reportReading(plRes, (d) => {
          const cogs = d.cost_of_sales?.total_paise;
          const opex = d.operating_expenses?.total_paise;
          return typeof cogs === "number" && typeof opex === "number" ? cogs + opex : null;
        });
        const cashReading = reportReading(cfRes, (d) => d.closing_cash_paise);
        if (revenueReading.kind === "known") revenue = revenueReading.paise;
        if (expensesReading.kind === "known") expenses = expensesReading.paise;
        if (cashReading.kind === "known") cash = cashReading.paise;

        if (recentRes.error || journalCount.error) throw new Error("dashboard query failed");

        setStats({
          revenue_paise: revenue, expenses_paise: expenses, cash_paise: cash,
          journal_count: journalCount.count ?? 0,
        });
        setReadings({ revenue: revenueReading, expenses: expensesReading, cash: cashReading });
        setRecentEntries((recentRes.data as JournalEntry[]) ?? []);
      } catch {
        setStats({ revenue_paise: 0, expenses_paise: 0, cash_paise: 0, journal_count: 0 });
        setReadings({ revenue: { kind: "unknown" }, expenses: { kind: "unknown" }, cash: { kind: "unknown" } });
        setRecentEntries([]);
        setLoadFailed(true);
      } finally {
        // In a finally, not on the happy path: this loader had no error
        // handling at all, so a rejected request left it with setLoading(true)
        // still in effect and the skeleton spun for as long as the CA cared to
        // wait. 28 other loaders across the app are still written that way —
        // see the note in the commit; they are a separate pass, not this one.
        setLoading(false);
      }
    }
    load();
  }, [clientId, financialYear]);

  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    if (bankDecision === "wait") { setBankReading({ kind: "waiting" }); return; }
    if (bankDecision === "not_allowed") { setBankReading({ kind: "not_allowed" }); return; }
    let current = true;
    setBankReading({ kind: "waiting" });
    api.banking.unmatchedCount({ client_id: clientId })
      .then(
        (res) => { if (current) setBankReading(readingFromAnswer(res)); },
        () => { if (current) setBankReading({ kind: "failed" }); },
      );
    return () => { current = false; };
  }, [clientId, bankDecision]);

  const bankTile = unmatchedBankTile(bankReading);
  const netReadingPL = netReading(readings.revenue, readings.expenses);
  const netPL = netReadingPL.kind === "known" ? netReadingPL.paise : 0;
  /** A figure, or "—" when the load failed. Never a zero we cannot stand behind. */
  const unknownIfFailed = (value: string) => (loadFailed ? "—" : value);
  // The whole load did not fail, but one report may not have answered: its tiles are a dash and this says why.
  const unreadReports = loadFailed ? null : unreadReportsSentence(readings.revenue, readings.cash);

  if (loading) return (
    <LoadingRegion label="Loading the accounting dashboard" className="space-y-3 max-w-ps-data mx-auto">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {[...Array(4)].map((_, i) => <MetricCardSkeleton key={i} />)}
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        {[...Array(3)].map((_, i) => <MetricCardSkeleton key={i} />)}
      </div>
    </LoadingRegion>
  );

  return (
    <div className="space-y-5 max-w-ps-data mx-auto">
      {/* Every figure below is for one financial year, so the year is named
          and changeable here rather than assumed from elsewhere. */}
      <div className="flex items-center justify-end gap-2">
        <span className="text-2xs text-ps-hint">Figures for</span>
        <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange} ariaLabel="Dashboard financial year" />
      </div>
      {/* Say so, rather than presenting a failed load as a client with no
          activity. Zeros on an accounting dashboard are a claim about the
          books, and this one would be false. */}
      {loadFailed && (
        <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3 text-xs text-state-attention">
          These figures could not be loaded, so they are not shown. Check your
          connection and reopen this tab.
        </div>
      )}
      {unreadReports && (
        <div role="status" className="rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3 text-xs text-state-attention">
          {unreadReports}
        </div>
      )}

      {/* Stat strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <DashCard label="Revenue" value={unknownIfFailed(figureText(readings.revenue, fmt))} accent="in" href={`/clients/${clientId}/reports?report=pl`} />
        <DashCard label="Expenses" value={unknownIfFailed(figureText(readings.expenses, fmt))} accent="out" href={`/clients/${clientId}/reports?report=pl`} />
        <DashCard
          label={netPL >= 0 ? "Net Profit" : "Net Loss"}
          value={unknownIfFailed(figureText(netReadingPL, (paise) => fmt(Math.abs(paise))))}
          accent={netPL >= 0 ? "in" : "negative"}
          href={`/clients/${clientId}/reports?report=pl`}
        />
        <DashCard label="Cash & Bank" value={unknownIfFailed(figureText(readings.cash, fmt))} accent="plain" href={`/clients/${clientId}/reports?report=bs`} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        <DashCard label="Posted Entries (FY)" value={unknownIfFailed(String(stats.journal_count))} accent="plain" href={`/clients/${clientId}/reports?report=day-book`} />
        <DashCard
          label="Unmatched Bank Txns"
          value={bankTile.value}
          note={bankTile.note}
          accent={bankTile.attention ? "attention" : "plain"}
          action={bankTile.opensBank ? () => router.push(`/clients/${clientId}/bank/`) : undefined}
        />
        {/* Not behind the placeholder: the chart of accounts has its own loader
            and its own error, so it is still trustworthy when this one failed. */}
        <DashCard label="Accounts" value={String(accounts.length)} accent="plain" action={() => onNavigate("coa")} />
      </div>

      {/* Recently posted entries. Its own query has no entry_date filter (it
          orders by created_at and takes the last 5), so the label says
          "posted" rather than pinning it to the FY picker above — a client
          with thousands of entries this year sees the newest ones regardless
          of window. "View all" goes to the Day Book, which is unfiltered by
          source_type: the Journal tab below only ever shows manual entries
          (apex-accounting-reports-10), so a client with zero manual entries
          would land on "No manual journal entries" however many postings
          this list is showing. */}
      {recentEntries.length > 0 && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-4 py-3 border-b border-ps-border flex items-center justify-between">
            <p className="text-xs font-semibold text-ps-body">Recently Posted</p>
            <Link href={`/clients/${clientId}/reports?report=day-book`} className="text-xs text-link hover:underline">View all</Link>
          </div>
          <table className="w-full text-xs">
            <tbody className="divide-y divide-ps-border">
              {recentEntries.map((e) => (
                <tr key={e.id} className="hover:bg-ps-bg">
                  <td className="px-4 py-2.5 text-ps-label whitespace-nowrap w-24">{formatDate(e.entry_date)}</td>
                  <td className="px-3 py-2.5 text-ps-body truncate max-w-xs">{e.narration}</td>
                  <td className="px-3 py-2.5 text-ps-hint">{e.entry_type}</td>
                  <td className="px-4 py-2.5">
                    <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${e.is_posted ? "bg-state-ready-surface text-state-ready" : "bg-ps-muted text-ps-label"}`}>
                      {e.is_posted ? "Posted" : "Draft"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function DashCard({ label, value, accent, action, href, note }: { label: string; value: string; accent: "in" | "out" | "negative" | "attention" | "plain"; action?: () => void; href?: string; note?: string | null }) {
  // A figure's colour says what KIND of figure it is, never that a CA has work to do: money coming in,
  // money going out and a result below zero are the money tokens, on a plain card (the bank book's
  // shape); only the unmatched-bank tile, which does ask for a person, wears the attention state.
  const colors: Record<string, string> = {
    in: "bg-white border-ps-border", out: "bg-white border-ps-border", negative: "bg-white border-ps-border",
    attention: "bg-state-attention-surface border-state-attention-border", plain: "bg-white border-ps-border",
  };
  const textColors: Record<string, string> = {
    in: "text-money-in", out: "text-money-out", negative: "text-money-negative",
    attention: "text-state-attention", plain: "text-ps-ink",
  };
  const body = (
    <>
      <p className="text-3xs font-medium text-ps-label mb-1">{label}</p>
      <p className={`text-lg font-bold tabular-nums ${textColors[accent]}`}>{value}</p>
      {note && <p className="mt-0.5 text-3xs text-ps-hint">{note}</p>}
    </>
  );
  // A card with nowhere to go (the unmatched-bank tile for someone who may not open the Bank screen)
  // is a plain card: no tab stop, no hover lift, nothing that looks pressable and does nothing. The
  // button pins its content to the top (a button centres its content when a grid row stretches it),
  // so a sibling that gains a note line does not drop its label and figure below the others'.
  // A card that opens a report is a link (POST-A-588), so a middle-click opens the report in a new tab.
  if (href) {
    return (
      <Link href={href} className={`flex flex-col justify-start rounded-xl border p-4 text-left transition-shadow hover:shadow-sm ${colors[accent]}`}>
        {body}
      </Link>
    );
  }
  if (!action) {
    return <div className={`rounded-xl border p-4 text-left ${colors[accent]}`}>{body}</div>;
  }
  return (
    <button
      onClick={action}
      className={`flex flex-col justify-start rounded-xl border p-4 text-left transition-shadow hover:shadow-sm ${colors[accent]}`}
    >
      {body}
    </button>
  );
}

// ── Chart of Accounts ──────────────────────────────────────────────────────

/** The chart as a list of accounts, or the client's own groups of them (POST-B-189). */
function ChartOrGroups({ clientId, startWithGroups, children }: { clientId: string; startWithGroups: boolean; children: React.ReactNode }) {
  const [groups, setGroups] = useState(startWithGroups);
  const chip = (on: boolean) => `px-3 py-1.5 text-xs ${on ? "bg-ps-muted font-medium text-ps-ink" : "bg-white text-ps-label hover:text-ps-body"}`;
  return (
    <div className="space-y-4">
      <div role="group" aria-label="What to show of the chart" className="mx-auto flex max-w-ps-data">
        <button type="button" aria-pressed={!groups} onClick={() => setGroups(false)} className={`rounded-l-lg border border-ps-border ${chip(!groups)}`}>Accounts</button>
        <button type="button" aria-pressed={groups} onClick={() => setGroups(true)} className={`rounded-r-lg border border-l-0 border-ps-border ${chip(groups)}`}>Groups</button>
      </div>
      {groups ? <AccountGroups clientId={clientId} /> : children}
    </div>
  );
}

function ChartOfAccounts({ clientId, accounts, loading, error, onRefresh, onDrillDown, paintedFrom, refreshFailed }: { clientId: string; accounts: Account[]; loading: boolean; error?: string | null; onRefresh: () => void; onDrillDown: (accountId: string) => void; paintedFrom: number | null; refreshFailed: boolean }) {
  const TYPE_ORDER = ["Asset", "Liability", "Equity", "Revenue", "Expense"];
  // ACC-30: POST /api/accounting/accounts has taken create requests since it
  // was built (rbac-guarded, firm_id-scoped, the real chart_of_accounts
  // table) and no screen ever called it — this table rendered, and nothing
  // on it could add a row. `api.accounting.createAccount` sat in lib/api
  // unused for the same reason.
  const [showAdd, setShowAdd] = useState(false);

  // The type is a CATEGORY, written in words in its own sortable column. It used to wear five hues,
  // and two of them said something false: an Expense in the problem red and Revenue in the go-ahead
  // green. One quiet chip says the category; type order still drives the sort tie-break.

  const columns: Column<Account>[] = [
    { key: "account_code", header: "Code", accessor: (a) => a.account_code, searchable: true, sortable: true, sticky: true, hideable: false, width: "6rem",
      render: (a) => <span className="font-mono text-ps-label">{a.account_code}</span> },
    { key: "account_name", header: "Account", accessor: (a) => a.account_name, searchable: true, sortable: true, cardTitle: true,
      render: (a) => <span className="font-medium text-ps-ink">{a.account_name}</span> },
    { key: "account_type", header: "Type", accessor: (a) => a.account_type, sortable: true,
      render: (a) => <span className={`text-3xs font-semibold px-2 py-0.5 rounded-full text-ps-label bg-ps-muted`}>{a.account_type}</span> },
    { key: "account_subtype", header: "Subtype", accessor: (a) => a.account_subtype ?? "",
      render: (a) => <span className="text-ps-hint">{a.account_subtype ?? "—"}</span> },
    { key: "scope", header: "Scope", accessor: (a) => (a.client_id ? "Client" : "Firm"), align: "right",
      render: (a) => <span className="text-3xs px-1.5 py-0.5 rounded bg-ps-bg text-ps-hint">{a.client_id ? "Client" : "Firm"}</span> },
  ];

  const filters: FilterDef<Account>[] = [
    { key: "account_type", label: "Type", type: "select", accessor: (a) => a.account_type,
      options: TYPE_ORDER.map((t) => ({ value: t, label: t })) },
    { key: "is_active", label: "Status", type: "select", accessor: (a) => (a.is_active ? "active" : "inactive"),
      options: [{ value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }] },
  ];

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      <div className="flex items-center justify-between">
        <p className="text-xs text-ps-label">{accounts.length} accounts</p>
        <button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover"
        >
          <Plus size={12} /> Add Account
        </button>
      </div>

      {paintedFrom !== null && (
        <p role="status" className={`text-xs ${refreshFailed ? "text-state-attention" : "text-ps-hint"}`}>
          {refreshFailed
            ? `Showing the chart as it was read at ${readAtText(paintedFrom)}. It could not be refreshed, so it may not be current.`
            : `Showing the chart as it was read at ${readAtText(paintedFrom)} while the current one loads…`}
        </p>
      )}
      <DataTable
        data={accounts}
        columns={columns}
        filters={filters}
        getRowId={(a) => a.id}
        loading={loading}
        error={error}
        onRetry={onRefresh}
        onRefresh={onRefresh}
        searchPlaceholder="Search by code or name…"
        initialSort={{ key: "account_code", dir: "asc" }}
        persistKey="accounting.coa"
        emptyTitle="No accounts found"
        emptyDescription="Accounts are seeded from the firm-level chart of accounts."
        onRowClick={(a) => onDrillDown(a.id)}
      />

      {showAdd && (
        <AddAccountModal clientId={clientId} onClose={() => setShowAdd(false)} onSaved={onRefresh} />
      )}
    </div>
  );
}

// ── Journal Approval Queue (Phase 3.5) — single Draft → Approve → Post review ──
// One queue for every draft (manual + auto-generated, e.g. bank). Approving posts
// the journal to the books (backend-driven: FY-locked, audited) and fires deferred
// downstream actions like bank settlement. Drafts are off-books until approved.

interface QueueJournal {
  id: string; entry_date: string | null; reference_no: string | null; narration: string | null;
  entry_type: string | null; source_type: string | null; created_by: string | null;
  created_at: string | null; is_posted: boolean; posted_at: string | null;
  total_debit_paise: number; total_credit_paise: number; line_count: number;
}

const SOURCE_LABEL: Record<string, string> = {
  bank_transaction: "Bank", sales_invoice: "Sales Invoice", purchase_bill: "Purchase Bill",
  manual: "Manual",
};

function ApprovalQueue({ clientId }: { clientId: string }) {
  // Approve & Post asks `accounting` `write` and then the firm's rule (POST-A-456): where the firm has a Partner approve every manual
  // journal, only someone who may approve posts a draft. The rule is the server's answer for this person; while it is unknown the
  // button is offered to someone the route admits and the server decides.
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const postingRule = useJournalApprovalRule();
  const mayPost = canDo("accounting", "write") && postingRule.mayPost !== false;
  const [status, setStatus] = useState<"draft" | "posted">("draft");
  const [rows, setRows] = useState<QueueJournal[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true);
    try {
      const res = await api.accounting.journalsQueue({ client_id: clientId, status });
      if (!res.success) throw new Error("Couldn't load the approval queue.");
      setRows(res.data ?? []);
      setError(null);
    } catch (e) {
      setRows([]);
      setError(e instanceof Error ? e.message : "Couldn't load the approval queue.");
    } finally {
      setLoading(false);
    }
  }, [clientId, status]);
  useEffect(() => { load(); }, [load]);

  async function approve(id: string) {
    setBusy((b) => ({ ...b, [id]: true })); setError(null);
    try {
      const res = (await api.accounting.postDraftJournal(id)) as { success: boolean; error: string | null };
      if (res && res.success === false) setError(res.error ?? "Could not post the journal.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not post the journal."); }
    finally { setBusy((b) => ({ ...b, [id]: false })); }
  }

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      <div className="flex items-center justify-between">
        <div className="flex gap-1 bg-ps-muted p-1 rounded-lg w-fit">
          {([["draft", "Draft"], ["posted", "Posted"]] as const).map(([id, label]) => (
            <button key={id} onClick={() => setStatus(id)}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${status === id ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"}`}>
              {label}
            </button>
          ))}
        </div>
        <button disabled={loading} onClick={load} className="disabled:opacity-40 text-xs text-ps-label hover:text-ps-body">Refresh</button>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {loading ? <TableSkeleton cols={6} rows={5} /> : rows.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border p-10 text-center text-sm text-ps-hint shadow-sm">
          {status === "draft" ? "No drafts awaiting approval." : "No posted journals yet."}
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <table className="w-full text-xs">
            <thead className="bg-ps-bg text-ps-label"><tr>
              <th className="px-3 py-2 text-left font-medium">Date</th>
              <th className="px-3 py-2 text-left font-medium">Ref</th>
              <th className="px-3 py-2 text-left font-medium">Narration</th>
              <th className="px-3 py-2 text-left font-medium">Source</th>
              <th className="px-3 py-2 text-right font-medium">Debit</th>
              <th className="px-3 py-2 text-right font-medium">Credit</th>
              <th className="px-3 py-2 text-right font-medium">{status === "draft" ? "Action" : "Posted At"}</th>
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              {rows.map((j) => {
                const balanced = j.total_debit_paise === j.total_credit_paise && j.total_debit_paise > 0;
                return (
                  <tr key={j.id} className="hover:bg-ps-bg">
                    <td className="px-3 py-2 whitespace-nowrap text-ps-label">{j.entry_date ? String(j.entry_date).slice(0, 10) : "—"}</td>
                    <td className="px-3 py-2 font-mono text-ps-hint">{j.reference_no ?? "—"}</td>
                    <td className="px-3 py-2 max-w-[240px] truncate text-ps-body" title={j.narration ?? ""}>{j.narration ?? "—"}</td>
                    <td className="px-3 py-2"><span className="text-3xs px-1.5 py-0.5 rounded-full bg-ps-muted text-ps-label">{SOURCE_LABEL[j.source_type ?? "manual"] ?? "Manual"}</span></td>
                    <td className="px-3 py-2 text-right font-mono text-ps-body">{fmt(j.total_debit_paise)}</td>
                    <td className="px-3 py-2 text-right font-mono text-ps-body">{fmt(j.total_credit_paise)}</td>
                    <td className="px-3 py-2 text-right whitespace-nowrap">
                      {status === "draft" && mayPost ? (
                        <Button variant="plain" size="none" onClick={() => approve(j.id)} disabled={busy[j.id] || !balanced}
                          title={balanced ? "Approve & post to the ledger" : "Entry is not balanced"}
                          className="text-xs px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-50 disabled:cursor-not-allowed">
                          {busy[j.id] ? "Posting…" : "Approve & Post"}
                        </Button>
                      ) : status === "draft" ? (
                        <span className="text-ps-label">{permissionsRead ? "Awaiting someone who may post journal entries" : ""}</span>
                      ) : (
                        <span className="text-ps-label">{formatIstLabelled(j.posted_at)}</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <p className="text-3xs text-ps-hint text-center">
        Approving posts the draft to the books and triggers any deferred action (e.g. bank settlement); locked financial years are blocked.{" "}
        {postingRule.rule
          ? (postingRule.rule.approval_required
            ? "This firm has every manual journal approved before it posts: only someone who may approve posts a draft."
            : "This firm lets anyone who may write the books post a draft; a Partner can require approval in Settings.")
          : postingRule.error ?? ""}
      </p>
    </div>
  );
}
