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
  BarChart3, Bookmark, Boxes, Building2, ClipboardList, Landmark, Receipt, Scale, Share2, Star, TrendingUp, Truck, Users, Wallet,
} from "lucide-react";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { api } from "@/lib/api";
import { useClientEntityType } from "@/lib/clients/useClientEntityType";
import { usesScheduleIII, takesFirmLayout } from "@/lib/entityObligations";
import {
  REPORT_GROUPS, groupsFor, searchGroups, favouriteReports, toggleFavourite, readFavourites, favouritesKey, opensElsewhere,
  reportAt, findReport, type ReportGroup,
} from "@/lib/reports/clientReportDirectory";
import { GroupedIndex, type IndexGroup } from "@/components/ui/grouped-index";
import { PageHeader } from "@/components/ui/page-header";
import {
  addMyReport, myReportHref, myReportsKey, nameProblem, readMyReports, removeMyReport, shapeQuery, type MyReport,
} from "@/lib/reports/myReports";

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
  /** "My reports" (POST-A-707): reports shaped and saved under a name, kept in this browser like the stars. */
  myReports: MyReport[];
  saveMyReport: (entry: MyReport) => void;
  deleteMyReport: (id: string) => void;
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
  const myKey = myReportsKey(user?.id);
  const [myReports, setMyReports] = useState<MyReport[]>([]);
  // The foreign-currency entry is listed only where those books are switched on (env, firm and client gates), so an
  // INR-only client sees nothing it cannot use. Until the answer comes it is not listed.
  const [multiCurrency, setMultiCurrency] = useState(false);

  useEffect(() => {
    try { setFavourites(readFavourites(window.localStorage.getItem(storeKey))); } catch { setFavourites([]); }
  }, [storeKey]);

  useEffect(() => {
    try { setMyReports(readMyReports(window.localStorage.getItem(myKey))); } catch { setMyReports([]); }
  }, [myKey]);
  const keepMyReports = (next: MyReport[]) => {
    setMyReports(next);
    try { window.localStorage.setItem(myKey, JSON.stringify(next)); } catch { /* a browser that will not store keeps it for this visit */ }
  };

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
  const firmLayout = !entity.loading && !entity.error && takesFirmLayout(entity.entityType);
  // A report whose own read asks a permission the person does not hold is not offered (POST-A-454); one reached by a typed
  // address says so when it opens.
  const { can, resolved } = usePermissions();
  const groups = useMemo(
    () => groupsFor(REPORT_GROUPS, { multiCurrency, company, firmLayout, may: resolved ? can : undefined }),
    [multiCurrency, company, firmLayout, resolved, can]);

  const toggleStar = (id: string) => {
    const next = toggleFavourite(favourites, id);
    setFavourites(next);
    try { window.localStorage.setItem(storeKey, JSON.stringify(next)); } catch { /* a browser that will not store keeps the star for this visit */ }
  };

  return (
    <ReportsContext.Provider value={{
      clientId, groups, favourites, toggleStar, myReports,
      saveMyReport: (entry) => keepMyReports(addMyReport(myReports, entry)),
      deleteMyReport: (id) => keepMyReports(removeMyReport(myReports, id)),
    }}>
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
  "Star a report to keep it at the top, or shape one and save it under My reports. Both are kept in this browser, for you, and apply to every client.";
export const REPORTS_ACROSS_CLIENTS =
  "Reporting across clients (every client you can see) lives outside this workspace, under Reports in the main menu.";

function ReportsIndex() {
  const { clientId, groups, favourites, myReports } = useReports();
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
    // A saved report is listed while the report it shapes is one this client sees.
    ...(!searching && myReports.some((m) => findReport(groups, m.report))
      ? [{ id: "my-reports", label: "My reports", icon: Bookmark,
           entries: myReports.filter((m) => findReport(groups, m.report))
             .map((m) => {
               // A report drawn at an address of its own (the ageing, the bank book, ratios, trend) opens there; its shape is
               // the address's own and nothing more is added to it.
               const own = findReport(groups, m.report)!.entry.href;
               return { id: `my:${m.id}`, label: m.name, href: own.startsWith("reports?report=") ? myReportHref(clientId, m) : href(own), elsewhere: null };
             }) }]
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
  const shape = shapeQuery(useSearchParams() ?? new URLSearchParams());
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
      actions={<>{actions}<SaveUnderMyReports report={id} shape={shape} /></>}
    />
  );
}

/** Save the report as it is shaped now under a name in "My reports", or say it is saved and offer to remove it. What is saved
 *  is the address (the report and its shape), never a figure, and it is kept in this browser like the stars. */
function SaveUnderMyReports({ report, shape }: { report: string; shape: string }) {
  const { myReports, saveMyReport, deleteMyReport } = useReports();
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const saved = myReports.find((m) => m.report === report && m.query === shape);
  if (saved) {
    return (
      <span className="inline-flex items-center gap-2 text-xs text-ps-label">
        <Bookmark size={13} className="text-brand" fill="currentColor" aria-hidden /> Saved as &ldquo;{saved.name}&rdquo;
        <button type="button" onClick={() => deleteMyReport(saved.id)} className="text-link hover:underline">Remove from My reports</button>
      </span>
    );
  }
  if (!naming) {
    return (
      <button type="button" onClick={() => { setNaming(true); setProblem(null); }}
        className="inline-flex items-center gap-1.5 rounded border border-ps-border bg-white px-3 py-1 text-xs font-medium text-ps-body hover:bg-ps-bg">
        <Bookmark size={13} aria-hidden /> Save under My reports
      </button>
    );
  }
  const save = () => {
    const why = nameProblem(name, myReports, report);
    if (why) { setProblem(why); return; }
    const id = typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${report}-${myReports.length + 1}-${name.trim()}`;
    saveMyReport({ id, name: name.trim(), report, query: shape });
    setNaming(false); setName("");
  };
  return (
    <form className="flex flex-wrap items-start gap-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <div>
        <input aria-label="Name for this report" autoFocus value={name} onChange={(e) => { setName(e.target.value); setProblem(null); }}
          placeholder="Name it" aria-invalid={problem ? true : undefined}
          className={`w-48 rounded border px-2 py-1 text-xs ${problem ? "border-state-problem" : "border-ps-border"}`} />
        {problem && <p role="alert" className="mt-1 text-3xs text-state-problem">{problem}</p>}
        <p className="mt-1 text-3xs text-ps-hint">Kept in this browser, for you. It opens on the year you are looking at.</p>
      </div>
      <button type="submit" className="rounded bg-gold px-3 py-1 text-xs font-medium text-brand-dark hover:bg-gold-hover">Save</button>
      <button type="button" onClick={() => { setNaming(false); setName(""); setProblem(null); }}
        className="rounded border border-ps-border px-3 py-1 text-xs text-ps-body hover:bg-ps-bg">Cancel</button>
    </form>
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
