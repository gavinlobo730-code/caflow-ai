"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ArrowLeft, ArrowRight, BarChart3, Boxes, Building2, ClipboardList, Landmark, Receipt, Scale, Search, Share2, Star,
  TrendingUp, Truck, Users, Wallet,
} from "lucide-react";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { useAuth } from "@/lib/auth/AuthContext";
import { api } from "@/lib/api";
import { useLedgerSpan } from "@/lib/accounting/useLedgerSpan";
import BooksExportCard from "@/components/reports/BooksExportCard";
import ExportAndShare from "@/components/reports/ExportAndShare";
import { FXReports } from "@/components/reports/ClientFxReports";
import { StatementAnalysisPanel } from "@/components/accounting/StatementAnalysisPanel";
import ScheduleIIIStatements from "@/components/accounting/ScheduleIIIStatements";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { useClientEntityType } from "@/lib/clients/useClientEntityType";
import { usesScheduleIII } from "@/lib/entityObligations";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import {
  REPORT_GROUPS, groupsFor, searchGroups, favouriteReports, toggleFavourite, readFavourites, favouritesKey,
  type ReportEntry,
} from "@/lib/reports/clientReportDirectory";

/**
 * The client's reports, in one place (POST-A-680, the owner's decision of 7-12-2026).
 *
 * THIS IS A DIRECTORY, NOT A SECOND COPY OF ANYTHING. Every entry opens the screen that already computes that report
 * (lib/reports/clientReportDirectory.ts lists them). A reporting section that re-derived the same numbers beside the
 * module that owns them is how two P&Ls end up disagreeing six months later, and the one a CA quotes to their client is
 * whichever they opened last.
 *
 * The Accounting tab's Reports part lives here now, as three views of this page (`?view=`, a query parameter and not a
 * new route, decision D10): Export and share, Statement analysis, and Foreign currency. Each moved with what it reads and
 * computes unchanged. The Accounting tab's old address for it comes here. A fourth view, Schedule III statements, is the
 * firm's Schedule III page drawn for this client (POST-A-678).
 *
 * A search box finds a report by its name and the other words a person might use for it, and a star keeps a report at
 * the top. The stars are a per-viewer convenience kept in this browser, and the page says so: they are not the firm's
 * record of anything (scripts/a-browser-only-screen-says-so.test.ts allowlists this page with that reason).
 *
 * WHEN A REPORT IS BUILT TO LIVE HERE rather than inside a module, it must obey the rule in CLAUDE.md: no report may
 * fetch rows proportional to transaction volume. It reads a pre-aggregated table maintained by triggers
 * (account_period_balances) or a SQL function that aggregates server-side (public.cash_flow_report).
 */

const GROUP_ICONS: Record<string, typeof BarChart3> = {
  financial: Scale, books: ClipboardList, receivables: Users, payables: Truck, gst: Receipt, tds: Landmark,
  "income-tax": TrendingUp, payroll: Wallet, inventory: Boxes, "fixed-assets": Building2, analysis: BarChart3,
  export: Share2,
};

/** Named honestly. These do NOT link anywhere, because they do not exist. Empty today; the next gap belongs here. */
const NOT_BUILT: { title: string; why: string }[] = [];

export default function ClientReportsPage() {
  // Not useParams(): apps/web is a static export and Cloudflare's 200-rewrite serves the pre-rendered "_placeholder"
  // HTML for every real client URL, so useParams().id is the literal "_placeholder". useClientNav reads the real UUID
  // out of window.location.
  const { clientId } = useClientNav();
  const view = useSearchParams().get("view");
  if (view === "export") return <ExportView clientId={clientId} />;
  if (view === "analysis") return <AnalysisView clientId={clientId} />;
  if (view === "fx") return <FxView clientId={clientId} />;
  if (view === "schedule-iii") return <ScheduleIIIView clientId={clientId} />;
  return <Directory clientId={clientId} />;
}

// ── The directory ───────────────────────────────────────────────────────────

function Directory({ clientId }: { clientId: string }) {
  const { user } = useAuth();
  const storeKey = favouritesKey(user?.id);
  const [query, setQuery] = useState("");
  const [favourites, setFavourites] = useState<string[]>([]);
  // The foreign-currency entry is listed only where those books are switched on (env, firm and client gates), so an
  // INR-only client sees nothing it cannot use. Until the answer comes it is not listed.
  const [multiCurrency, setMultiCurrency] = useState(false);

  useEffect(() => {
    try { setFavourites(readFavourites(window.localStorage.getItem(storeKey))); } catch { setFavourites([]); }
  }, [storeKey]);

  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    let cancelled = false;
    (async () => {
      try {
        const res = await api.currencies.policy({ client_id: clientId }) as { success: boolean; data: { active?: boolean } | null };
        if (!cancelled) setMultiCurrency(Boolean(res?.success && res.data?.active));
      } catch { if (!cancelled) setMultiCurrency(false); }
    })();
    return () => { cancelled = true; };
  }, [clientId]);

  // Schedule III binds companies, so its view is listed only once the client is known to be one.
  const entity = useClientEntityType(clientId);
  const company = !entity.loading && !entity.error && usesScheduleIII(entity.entityType);
  const groups = useMemo(() => groupsFor(REPORT_GROUPS, { multiCurrency, company }), [multiCurrency, company]);
  const found = useMemo(() => searchGroups(groups, query), [groups, query]);
  const starred = useMemo(() => favouriteReports(groups, favourites), [groups, favourites]);
  const searching = query.trim() !== "";

  const toggle = (id: string) => {
    const next = toggleFavourite(favourites, id);
    setFavourites(next);
    try { window.localStorage.setItem(storeKey, JSON.stringify(next)); } catch { /* a browser that will not store keeps the star for this visit */ }
  };

  return (
    <div className="p-4 sm:p-6 max-w-3xl mx-auto space-y-6">
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">Reports</h2>
        <p className="text-xs text-ps-hint mt-0.5">
          This client&apos;s reports, in one place. Each report opens where it is computed, so there is only ever one
          set of figures.
        </p>
      </div>

      <div>
        <label className="relative block">
          <span className="sr-only">Find a report</span>
          <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ps-hint" aria-hidden />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Find a report, such as GSTR-3B"
            className="w-full rounded-lg border border-ps-border bg-white py-2 pl-9 pr-3 text-sm text-ps-ink placeholder:text-ps-hint focus:border-brand focus:outline-none"
          />
        </label>
        <p className="text-3xs text-ps-hint mt-1.5">
          Star a report to keep it at the top. Your stars are kept in this browser, for you, and apply to every client.
        </p>
      </div>

      {!searching && starred.length > 0 && (
        <GroupCard id="favourites" title="Favourites" desc="The reports you starred" icon={Star}
          reports={starred} clientId={clientId} favourites={favourites} onToggle={toggle} />
      )}

      {searching && found.length === 0 && (
        <p className="rounded-xl border border-dashed border-ps-border bg-white px-5 py-6 text-center text-sm text-ps-label">
          No report matches &ldquo;{query.trim()}&rdquo;. Try another word, such as GSTR-3B, ageing or payroll.
        </p>
      )}

      {found.map((g) => (
        <GroupCard key={g.id} id={g.id} title={g.title} desc={g.desc} icon={GROUP_ICONS[g.id] ?? BarChart3}
          reports={g.reports} clientId={clientId} favourites={favourites} onToggle={toggle} />
      ))}

      {NOT_BUILT.length > 0 && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-5 py-4 border-b border-ps-border">
            <p className="text-xs font-semibold text-ps-body">Not built yet</p>
            <p className="text-3xs text-ps-hint mt-0.5">Listed so the gap is visible. These are not links.</p>
          </div>
          <div className="divide-y divide-ps-border">
            {NOT_BUILT.map((n) => (
              <div key={n.title} className="px-5 py-3">
                <p className="text-xs font-medium text-ps-label">{n.title}</p>
                <p className="text-2xs text-ps-hint mt-0.5">{n.why}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      <p className="text-2xs text-ps-label">
        Reporting across clients (every client you can see) lives outside this workspace, under Reports in the main menu.
      </p>
    </div>
  );
}

function GroupCard({ id, title, desc, icon: Icon, reports, clientId, favourites, onToggle }: {
  id: string; title: string; desc: string; icon: typeof BarChart3; reports: ReportEntry[]; clientId: string;
  favourites: string[]; onToggle: (id: string) => void;
}) {
  return (
    <section aria-labelledby={`reports-${id}`} className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-5 py-4 border-b border-ps-border flex items-center gap-3">
        <div className="w-8 h-8 rounded-lg border border-brand-light bg-brand-surface flex items-center justify-center flex-shrink-0">
          <Icon size={15} className="text-brand" aria-hidden />
        </div>
        <div className="min-w-0">
          <h3 id={`reports-${id}`} className="text-xs font-semibold text-ps-body">{title}</h3>
          <p className="text-3xs text-ps-hint mt-0.5">{desc}</p>
        </div>
      </div>
      <ul className="divide-y divide-ps-border">
        {reports.map((r) => {
          const on = favourites.includes(r.id);
          return (
            <li key={r.id} className="flex items-stretch">
              <Link href={`/clients/${clientId}/${r.href}`}
                className="flex-1 min-w-0 pl-5 pr-2 py-3 flex items-center gap-4 hover:bg-ps-bg text-left transition-colors group">
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <p className="text-xs font-medium text-ps-ink">{r.title}</p>
                    {r.statute && (
                      <span className="text-3xs font-medium px-2 py-0.5 rounded-full bg-ps-muted text-ps-label">{r.statute}</span>
                    )}
                  </div>
                  <p className="text-2xs text-ps-label mt-0.5">{r.desc}</p>
                </div>
                <ArrowRight size={14} className="text-ps-disabled group-hover:text-ps-label flex-shrink-0" aria-hidden />
              </Link>
              <button
                type="button"
                onClick={() => onToggle(r.id)}
                aria-pressed={on}
                aria-label={on ? `Remove ${r.title} from favourites` : `Star ${r.title}`}
                title={on ? "Remove from favourites" : "Keep at the top"}
                className="flex w-11 flex-shrink-0 items-center justify-center hover:bg-ps-bg">
                <Star size={15} className={on ? "text-brand" : "text-ps-hint"} fill={on ? "currentColor" : "none"} aria-hidden />
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

// ── The three views the Accounting tab's Reports part became ────────────────

function ViewFrame({ clientId, title, desc, children }: { clientId: string; title: string; desc: string; children: React.ReactNode }) {
  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-5">
      <Link href={`/clients/${clientId}/reports`} className="inline-flex min-h-6 items-center gap-1 py-1 text-xs text-ps-label hover:text-ps-body">
        <ArrowLeft size={12} aria-hidden /> All reports
      </Link>
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">{title}</h2>
        <p className="text-xs text-ps-hint mt-0.5">{desc}</p>
      </div>
      {children}
    </div>
  );
}

/** Accrual or cash, kept in the address as the statements on the Accounting tab keep it, so an export matches them. */
function useBasis(): ["accrual" | "cash", (b: "accrual" | "cash") => void] {
  const params = useSearchParams();
  const router = useRouter();
  const basis = (params.get("basis") as "accrual" | "cash") ?? "accrual";
  const set = (b: "accrual" | "cash") => {
    const next = new URLSearchParams(params.toString());
    next.set("basis", b);
    router.replace(`?${next.toString()}`, { scroll: false });
  };
  return [basis, set];
}

function BasisToggle({ basis, onChange }: { basis: "accrual" | "cash"; onChange: (b: "accrual" | "cash") => void }) {
  return (
    <div role="group" aria-label="Basis" className="flex rounded border border-ps-border overflow-hidden text-xs">
      <button type="button" aria-pressed={basis === "accrual"} onClick={() => onChange("accrual")}
        className={`px-3 py-1 font-medium transition-colors ${basis === "accrual" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>Accrual</button>
      <button type="button" aria-pressed={basis === "cash"} onClick={() => onChange("cash")}
        className={`px-3 py-1 font-medium border-l border-ps-border transition-colors ${basis === "cash" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>Cash</button>
    </div>
  );
}

function ExportView({ clientId }: { clientId: string }) {
  const [financialYear, setFinancialYear] = useState(getCurrentFinancialYear());
  const [basis, setBasis] = useBasis();
  return (
    <ViewFrame clientId={clientId} title="Export and share"
      desc="The statements as Excel workbooks or on this client's portal, on the basis chosen here.">
      <div className="flex justify-end"><BasisToggle basis={basis} onChange={setBasis} /></div>
      <ExportAndShare clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} />
      <BooksExportCard clientId={clientId} />
    </ViewFrame>
  );
}

function AnalysisView({ clientId }: { clientId: string }) {
  const [financialYear, setFinancialYear] = useState(getCurrentFinancialYear());
  const [basis, setBasis] = useBasis();
  return (
    <ViewFrame clientId={clientId} title="Statement analysis"
      desc="A short narrative over the year's P&L and Balance Sheet, with the ratios it is written from.">
      <div className="flex flex-wrap items-center justify-end gap-2">
        <FinancialYearPicker value={financialYear} onChange={setFinancialYear} ariaLabel="Analysis financial year" />
        <BasisToggle basis={basis} onChange={setBasis} />
      </div>
      <StatementAnalysisPanel clientId={clientId} financialYear={financialYear} basis={basis} />
    </ViewFrame>
  );
}

/** The Schedule III statements of this client, which were a firm page with a client picker until POST-A-678 (the owner's
 *  decision of 7-12-2026, IST). The firm page stays for its other clients and its all-clients view. */
function ScheduleIIIView({ clientId }: { clientId: string }) {
  // Reached by an old link or a typed address for a client Schedule III does not bind: say so and point to the client's
  // own statements rather than draw a format that does not apply (lib/entityObligations.usesScheduleIII).
  const entity = useClientEntityType(clientId);
  return (
    <ViewFrame clientId={clientId} title="Schedule III statements"
      desc="The Balance Sheet and the Statement of Profit and Loss in the Schedule III layout, with the preceding year beside them, computed by the server.">
      {entity.loading ? (
        <LoadingRegion label="Checking what kind of entity this client is">
          <SkeletonText lines={2} />
        </LoadingRegion>
      ) : entity.error ? (
        <p role="alert" className="text-sm text-state-problem">
          This client&apos;s entity type could not be read, so whether Schedule III applies is not known. Reload to try again.
        </p>
      ) : usesScheduleIII(entity.entityType) ? (
        <ScheduleIIIStatements clientId={clientId} />
      ) : (
        <p role="status" className="text-sm text-ps-label">
          Schedule III is the format the Companies Act prescribes for a company, and this client is not recorded as one. Its
          {" "}<Link href={`/clients/${clientId}/accounting?tab=pl`} className="text-link hover:text-link-hover">Profit &amp; Loss</Link> and
          {" "}<Link href={`/clients/${clientId}/accounting?tab=balance-sheet`} className="text-link hover:text-link-hover">Balance Sheet</Link> are on Accounting.
        </p>
      )}
    </ViewFrame>
  );
}

function FxView({ clientId }: { clientId: string }) {
  const [financialYear, setFinancialYear] = useState(getCurrentFinancialYear());
  // One read of the client's ledger span for this view, passed down as the Accounting tab passes its own.
  const ledgerSpan = useLedgerSpan(clientId);
  return (
    <ViewFrame clientId={clientId} title="Foreign currency"
      desc="Exposure, realised and unrealised gain or loss, open items and the rate audit, across the foreign-currency documents.">
      <FXReports clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} ledgerSpan={ledgerSpan} />
    </ViewFrame>
  );
}
