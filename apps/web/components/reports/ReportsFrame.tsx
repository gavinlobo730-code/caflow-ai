"use client";

/**
 * A client's Reports, as a list of headings beside the report that is open (POST-A-681, the owner's decision of 11-12-2026,
 * IST: "reports must open in report section only").
 *
 * The frame is the Reports section's layout, so the report pages under `reports/` (ageing, the cash and bank book, ratios,
 * trend) and every report drawn on the Reports page itself (`reports?report=`) sit beside the same list. It holds what the
 * list and a report's heading both need: the groups this client sees (foreign currency only where those books are on,
 * Schedule III only for a company) and the person's stars.
 *
 * THE STARS are a per-viewer convenience kept in this browser, and the Reports home says so: they are not the firm's
 * record of anything (scripts/a-browser-only-screen-says-so.test.ts names the Reports page with that reason).
 */
import { createContext, Suspense, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import {
  BarChart3, Boxes, Building2, ClipboardList, Landmark, Receipt, Scale, Share2, Star, TrendingUp, Truck, Users, Wallet,
} from "lucide-react";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { api } from "@/lib/api";
import { useClientEntityType } from "@/lib/clients/useClientEntityType";
import { usesScheduleIII } from "@/lib/entityObligations";
import {
  REPORT_GROUPS, groupsFor, searchGroups, favouriteReports, toggleFavourite, readFavourites, favouritesKey, opensElsewhere,
  reportAt, findReport, type ReportGroup,
} from "@/lib/reports/clientReportDirectory";
import { GroupedIndex, type IndexGroup } from "@/components/ui/grouped-index";
import { PageHeader } from "@/components/ui/page-header";

export const GROUP_ICONS: Record<string, typeof BarChart3> = {
  financial: Scale, books: ClipboardList, receivables: Users, payables: Truck, gst: Receipt, tds: Landmark,
  "income-tax": TrendingUp, payroll: Wallet, inventory: Boxes, "fixed-assets": Building2, analysis: BarChart3,
  export: Share2,
};

interface ReportsState {
  clientId: string;
  /** The groups this client sees. */
  groups: ReportGroup[];
  favourites: string[];
  toggleStar: (id: string) => void;
}

const ReportsContext = createContext<ReportsState | null>(null);

export function useReports(): ReportsState {
  const ctx = useContext(ReportsContext);
  if (!ctx) throw new Error("useReports is read inside the Reports section's frame");
  return ctx;
}

export default function ReportsFrame({ children }: { children: ReactNode }) {
  // Not useParams(): the static export serves the "_placeholder" page for every client, so the real id is read from the
  // address by useClientNav.
  const { clientId } = useClientNav();
  const { user } = useAuth();
  const storeKey = favouritesKey(user?.id);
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
  // A report whose own read asks a permission the person does not hold is not offered (POST-A-454); one reached by a typed
  // address says so when it opens.
  const { can, resolved } = usePermissions();
  const groups = useMemo(
    () => groupsFor(REPORT_GROUPS, { multiCurrency, company, may: resolved ? can : undefined }),
    [multiCurrency, company, resolved, can]);

  const toggleStar = (id: string) => {
    const next = toggleFavourite(favourites, id);
    setFavourites(next);
    try { window.localStorage.setItem(storeKey, JSON.stringify(next)); } catch { /* a browser that will not store keeps the star for this visit */ }
  };

  return (
    <ReportsContext.Provider value={{ clientId, groups, favourites, toggleStar }}>
      <div className="flex min-h-full flex-col lg:flex-row">
        {/* The list reads the address's query, which a static export may only do inside a Suspense boundary; the report
            beside it is outside the boundary, so it is drawn once. */}
        <Suspense fallback={null}>
          <ReportsIndex />
        </Suspense>
        <div className="min-w-0 flex-1">{children}</div>
      </div>
    </ReportsContext.Provider>
  );
}

/** What the Reports home says under its name, on a laptop and, above the headings, on a phone. */
export const REPORTS_HOME_SUBTITLE =
  "This client's reports, in one place. Choose one from the list and it opens here, so there is only ever one set of figures.";
export const REPORTS_HOME_NOTE =
  "Star a report to keep it at the top. Your stars are kept in this browser, for you, and apply to every client.";
export const REPORTS_ACROSS_CLIENTS =
  "Reporting across clients (every client you can see) lives outside this workspace, under Reports in the main menu.";

function ReportsIndex() {
  const { clientId, groups, favourites } = useReports();
  const active = reportAt(usePathname() ?? "", useSearchParams());
  const [query, setQuery] = useState("");
  const searching = query.trim() !== "";
  const shown = useMemo(() => searchGroups(groups, query), [groups, query]);
  const starred = useMemo(() => favouriteReports(groups, favourites), [groups, favourites]);
  const href = (h: string) => `/clients/${clientId}/${h}`;
  const index: IndexGroup[] = [
    ...(!searching && starred.length > 0
      ? [{ id: "favourites", label: "Favourites", icon: Star,
           entries: starred.map((r) => ({ id: r.id, label: r.title, href: href(r.href), elsewhere: opensElsewhere(r) })) }]
      : []),
    ...shown.map((g) => ({
      id: g.id, label: g.title, icon: GROUP_ICONS[g.id] ?? BarChart3,
      entries: g.reports.map((r) => ({ id: r.id, label: r.title, href: href(r.href), elsewhere: opensElsewhere(r) })),
    })),
  ];
  return (
    <GroupedIndex
      title="Reports"
      allLabel="All reports"
      chooseLabel="Choose a report"
      groups={index}
      activeId={active}
      search={{ value: query, onChange: setQuery, placeholder: "Find a report" }}
      homeOnPhone={{ subtitle: REPORTS_HOME_SUBTITLE, note: (
        <>
          <p className="mt-1.5 text-3xs text-ps-hint">{REPORTS_HOME_NOTE}</p>
          <p className="mt-1.5 text-3xs text-ps-hint">{REPORTS_ACROSS_CLIENTS}</p>
        </>
      ) }}
      noMatch={<p className="px-1 text-sm text-ps-label">No report matches &ldquo;{query.trim()}&rdquo;. Try another word, such as GSTR-3B, ageing or payroll.</p>}
    />
  );
}

/**
 * The heading of an open report: Reports and its group above, the report's name with its section of the Act and a star,
 * and one line saying what it is. `actions` sit top right, as on every screen's heading.
 */
export function ReportHeader({ id, actions }: { id: string; actions?: ReactNode }) {
  const { clientId, groups, favourites, toggleStar } = useReports();
  const found = findReport(groups, id);
  if (!found) return null;
  const { group, entry } = found;
  const on = favourites.includes(entry.id);
  return (
    <PageHeader
      breadcrumbs={[{ label: "Reports", href: `/clients/${clientId}/reports` }, { label: group.title }]}
      title={entry.title}
      subtitle={entry.desc}
      meta={
        <>
          {entry.statute && (
            <span className="rounded-full bg-ps-muted px-2 py-0.5 text-3xs font-medium text-ps-label">{entry.statute}</span>
          )}
          <button
            type="button"
            onClick={() => toggleStar(entry.id)}
            aria-pressed={on}
            aria-label={on ? `Remove ${entry.title} from favourites` : `Star ${entry.title}`}
            title={on ? "Remove from favourites" : "Keep at the top of the list"}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md hover:bg-ps-muted">
            <Star size={16} className={on ? "text-brand" : "text-ps-hint"} fill={on ? "currentColor" : "none"} aria-hidden />
          </button>
        </>
      }
      actions={actions}
    />
  );
}

/** A Reports address that names a report this client does not see, or none the page draws. */
export function ReportNotHere({ clientId }: { clientId: string }) {
  return (
    <p role="status" className="text-sm text-ps-label">
      This report is not listed for this client. Choose one from the list, or go to the{" "}
      <Link href={`/clients/${clientId}/reports`} className="text-link underline hover:text-link-hover">Reports home</Link>.
    </p>
  );
}
