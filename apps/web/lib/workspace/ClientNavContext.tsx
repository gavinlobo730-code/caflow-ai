"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { usePathname } from "next/navigation";
import { currentFinancialYearLabel } from "@/lib/dateMath";
import { getSupabaseClient } from "@/lib/supabase/client";
import { PLACEHOLDER_CLIENT_ID, clientIdFromRouter, startingResolution, type ClientResolution } from "./clientGate";
import { workspaceTileOffered } from "./tileOffered";

export { PLACEHOLDER_CLIENT_ID } from "./clientGate";
export type { ClientResolution, GateVerdict } from "./clientGate";
export { gateVerdict, refusalAddress, clientSectionSegment } from "./clientGate";

export type ClientSection =
  | "overview"
  | "accounting"
  | "sales"
  | "purchases"
  | "bank"
  | "inventory"
  | "compliance"
  | "payroll"
  | "fixed-assets"
  | "year-end"
  | "tax"
  | "reports"
  | "documents"
  | "tasks"
  | "portal"
  | "ai-insights"
  | "lifecycle"
  | "relationships"
  | "health"
  | "knowledge"
  | "instructions";

export interface ClientSectionConfig {
  id: ClientSection;
  label: string;
  href: (clientId: string) => string;
  /**
   * The permission the section's own first read asks, READ OFF THE ROUTE (POST-A-454), so the client menu does not offer a
   * section that refuses the person on arrival. The same two fields a workspace tile carries, asked by the same rule
   * (`lib/workspace/tileOffered.ts`). An absent field means every member of staff the section is shown to can read it.
   * `scripts/a-client-section-asks-what-its-page-asks.test.ts` holds each pair to its route.
   */
  requires?: readonly [resource: string, action: string];
  requiresAnyOf?: ReadonlyArray<readonly [resource: string, action: string]>;
  /** What every page INSIDE the section asks, where that is more than the section's own opening page asks. */
  insideRequires?: readonly [resource: string, action: string];
}

// "reports" IS BACK, and the reasons it was pulled are worth keeping in view.
// It was a static "Coming in Phase 1" placeholder with no data behind it, so
// every client saw a permanent dead nav link, and it cost 2 of Cloudflare Pages'
// 100 dynamic redirect rules to serve a card nobody could use — that budget was
// then the binding constraint on adding real routes, and overrunning it once made
// the whole client workspace 404 (it ended with the redirect file on 19-12-2026).
//
// What is different: it is not a placeholder this time. The section opens onto
// the reports that ALREADY exist across the workspace, so it is useful on the
// day it ships and has somewhere to grow, rather than promising a later phase.
// The rule budget was checked before adding it back, not after — 88 of 100 in
// use, and a section costs 2. Check it again before adding the next one.
//
// The firm-wide /reports/ page is a separate, fully working feature and is
// unaffected.
//
// "products-services" is likewise omitted: Products & Services management
// lives entirely inside ServiceCataloguePicker's "+ Add Product/Service"
// overlay (ProductServiceManagerPanel, mode="overlay") on a Sales Invoice
// line — there is no standalone sidebar destination for it.
export const CLIENT_SECTIONS: ClientSectionConfig[] = [
  { id: "overview",     label: "Overview",      href: (id) => `/clients/${id}/overview/` },
  // accounting.py profit-loss / cash-flow, the dashboard's first reads → rbac("accounting", "read").
  { id: "accounting",   label: "Accounting",    href: (id) => `/clients/${id}/accounting/`, requires: ["accounting", "read"] },
  // The Sales screen opens on Sales Invoices, whose first reads are the unfinished-invoice lists (accounting read).
  { id: "sales",        label: "Sales",         href: (id) => `/clients/${id}/sales/`, requires: ["accounting", "read"] },
  // As Sales. The bill list is read under row security and asks no pair, but every tab beside it, and a bill opened from it, asks the books: a person whose
  // access does not take in the books was shown a list whose every row was refused (POST-A-447).
  { id: "purchases",    label: "Purchases",     href: (id) => `/clients/${id}/purchases/`, requires: ["accounting", "read"] },
  // Banking is its own section rather than an Accounting tab: it is a
  // sequential pipeline (import -> categorize -> post -> reconcile) done in
  // order, where the financial statements next door are jumped to directly.
  // banking accounts list → rbac("banking", "read").
  { id: "bank",         label: "Bank",          href: (id) => `/clients/${id}/bank/`, requires: ["banking", "read"] },
  // inventory stock summary and items → rbac("accounting", "read").
  { id: "inventory",    label: "Inventory",     href: (id) => `/clients/${id}/inventory/`, requires: ["accounting", "read"] },
  { id: "compliance",   label: "Compliance",    href: (id) => `/clients/${id}/compliance/` },
  // payroll.py list_runs, the dashboard's first read → rbac("payroll", "read"); an Executive or a Reviewer was offered
  // the section and shown only the refusal (POST-A-447).
  { id: "payroll",      label: "Payroll",       href: (id) => `/clients/${id}/payroll/`, requires: ["payroll", "read"] },
  // fixed_assets.py list → rbac("accounting", "read").
  { id: "fixed-assets", label: "Fixed Assets",  href: (id) => `/clients/${id}/fixed-assets/`, requires: ["accounting", "read"] },
  // year-end engagements list → rbac("year_end", "read").
  { id: "year-end",     label: "Year End",      href: (id) => `/clients/${id}/year-end/`, requires: ["year_end", "read"] },
  { id: "tax",          label: "Tax",           href: (id) => `/clients/${id}/tax/` },
  // An index whose every report reads the books or the bank, so it is offered to someone who may read either.
  { id: "reports",      label: "Reports",       href: (id) => `/clients/${id}/reports/`,
    requiresAnyOf: [["accounting", "read"], ["banking", "read"]], insideRequires: ["accounting", "read"] },
  { id: "documents",    label: "Documents",     href: (id) => `/clients/${id}/documents/` },
  { id: "tasks",        label: "Tasks",         href: (id) => `/clients/${id}/tasks/` },
  { id: "portal",        label: "Portal",         href: (id) => `/clients/${id}/portal/` },
  // The client's AI (POST-A-677): "Ask the AI" reads this client only, and the rule-based Insights is a tab beside it.
  { id: "ai-insights",  label: "AI",             href: (id) => `/clients/${id}/ai-insights/` },
  { id: "lifecycle",    label: "Lifecycle",      href: (id) => `/clients/${id}/lifecycle/` },
  // "Related Parties", not "Relationships", and the ROUTE deliberately does not
  // move. The section is the input side of the AS 18 disclosure, Companies Act
  // s.185 and s.188 — a compliance note a statutory audit cannot omit — and the
  // old name read as CRM, which is most of why it looked like dead weight.
  // Renaming the SEGMENT would break links people hold and buy nothing: the
  // label is what a CA reads.
  { id: "relationships",label: "Related Parties", href: (id) => `/clients/${id}/relationships/` },
  { id: "health",       label: "Health",         href: (id) => `/clients/${id}/health/` },
  { id: "knowledge",    label: "Knowledge",      href: (id) => `/clients/${id}/knowledge/` },
  { id: "instructions", label: "Instructions",   href: (id) => `/clients/${id}/instructions/` },
];

// THE FINANCIAL YEAR IS NOT IN THIS CONTEXT ANY MORE
//
// It used to be: a `financialYear` + `setFinancialYear` pair, persisted to
// localStorage under "caflow.financialYear" and mirrored into ?fy=, driven by
// a selector in the client header.
//
// Eleven of the twenty-odd client pages read it. The rest ignored it. So the
// header could say "FY 2026-27" over a Tasks or Bank screen the year had no
// bearing on, and — worse — over a Sales screen whose own period filter said
// "Last Financial Year (FY 2025-26)" and was showing exactly that. Two
// controls, each correct, describing different periods, with the rows below
// belonging to one of them and no way to tell which.
//
// A period now belongs to the control that scopes the query, on the page that
// runs it. Removing the value from the context rather than merely hiding the
// selector is the point: while it is reachable here, the next page to want a
// year reaches for the global one and the whole shape comes back.
//
// getCurrentFinancialYear() stays — a page that needs a default needs this,
// and it is a pure function of the date rather than a shared mutable setting.

/** The client sections offered to the person (POST-A-454): each by the permission its first read asks, nothing withheld while
 *  the permissions are still being read. */
export function sectionsOffered(
  can: (resource: string, action: string) => boolean,
  resolved: boolean,
): ClientSectionConfig[] {
  return CLIENT_SECTIONS.filter((s) => workspaceTileOffered(s, can, resolved));
}

export function getCurrentFinancialYear(): string {
  return currentFinancialYearLabel();
}

/** The section an address under `/clients/<id>` is in, and whether it is a page inside that section. No section for the client's front door. */
export function sectionAsked(pathname: string): { section: ClientSectionConfig | null; inside: boolean } {
  const [, area, , name, ...rest] = pathname.replace(/\/+$/, "").split("/");
  const section = area === "clients" ? CLIENT_SECTIONS.find((s) => s.id === name) ?? null : null;
  return { section, inside: rest.length > 0 };
}

/** The permission the person lacks for that address, or null when it is theirs: the pair to name and to ask a Partner for. */
export function missingPairFor(
  section: ClientSectionConfig, inside: boolean, can: (resource: string, action: string) => boolean,
): readonly [string, string] | null {
  if (!workspaceTileOffered(section, can, true)) return section.requires ?? section.requiresAnyOf![0];
  const more = inside ? section.insideRequires : undefined;
  return more && !can(more[0], more[1]) ? more : null;
}

export function getSectionForPathname(pathname: string): ClientSection {
  const segments = pathname.split("/");
  // /clients/[id]/[section]
  const section = segments[3] as ClientSection | undefined;
  if (section && CLIENT_SECTIONS.some((s) => s.id === section)) return section;
  return "overview";
}

/**
 * ONE LOOKUP, TWO READERS.
 *
 * `ClientTopBar` used to run this query itself and keep the answer private, so
 * every screen under `/clients/[id]/**` rendered as though a client that does
 * not exist were simply slow to arrive. The bar and the layout's gate now read
 * the same answer; two lookups would be two answers, which is the mistake this
 * codebase keeps having to delete.
 *
 * The six states, and why "still loading", "does not exist" and "the lookup
 * failed" are three of them rather than one, are in `clientGate.ts` — which
 * has no imports so a `node --test` guard can exercise the decision itself.
 */
export interface ResolvedClient {
  id: string;
  client_name: string;
  entity_type?: string;
  gstin?: string;
  /** `active` or `archived`. Read so the bar can say a client is archived and
   *  offer to restore it (sweep-clients-admin-05) — every module still opens
   *  for an archived client, so without it nothing on the screen said so. */
  status?: string | null;
  /** True for the firm's own practice, which is a client of itself (POST-A-532). The shell then draws the My practice bar and
   *  not a client's: no switcher, no health badge, and the practice's own screens on its menu. Only a Partner can read the row
   *  at all (guardrail G1), so nobody else is ever shown it. */
  is_internal?: boolean | null;
}

export interface ClientNavContextValue {
  clientId: string;
  /** The row, or null in every state but `"resolved"`. */
  client: ResolvedClient | null;
  resolution: ClientResolution;
  /** Re-run the lookup. For the `"unavailable"` state's Try again. */
  reloadClient: () => void;
}

const ClientNavContext = createContext<ClientNavContextValue | null>(null);

interface ClientNavProviderProps {
  children: React.ReactNode;
}

export function ClientNavProvider({ children }: ClientNavProviderProps) {
  // window.location.pathname is always the real browser URL, even when
  // Cloudflare's 200-rewrite serves _placeholder HTML for a real client ID.
  // useParams() would return "_placeholder" (from pre-rendered HTML data).
  const [fromLocation, setFromLocation] = useState<string>(() => {
    if (typeof window === "undefined") return "";
    const m = window.location.pathname.match(/^\/clients\/([^/]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  });
  // usePathname() can return _placeholder on the first paint of a page the rewrite serves (the pre-rendered segment), so
  // the browser's address is read again after every move. But a move inside the app draws the new screen BEFORE that
  // read, so the router's own address answers first whenever it names a real client: otherwise the first render after a
  // move from the client list or the general AI asked the server about client "" (12-12-2026, see clientIdFromRouter).
  const pathname = usePathname();
  useEffect(() => {
    const m = window.location.pathname.match(/^\/clients\/([^/]+)/);
    const id = m ? decodeURIComponent(m[1]) : "";
    setFromLocation(id);
  }, [pathname]);
  const clientId = clientIdFromRouter(pathname) ?? fromLocation;

  const [client, setClient] = useState<ResolvedClient | null>(null);
  // The state the SERVER renders, and it must be one that renders the page:
  // `output: "export"` builds this HTML with no window, so `clientId` is ""
  // there and every client screen would otherwise be pre-rendered as its own
  // refusal.
  const [resolution, setResolution] = useState<ClientResolution>("off-route");
  // Which id the row and the verdict above belong to. Until the effect below has started on a new id, a render that
  // already sees it is shown the id's starting state, never the previous client's row (a move from client A to B).
  const [resolvedFor, setResolvedFor] = useState<string>(clientId);
  const [attempt, setAttempt] = useState(0);
  const reloadClient = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    setResolvedFor(clientId);
    if (!clientId) { setClient(null); setResolution("off-route"); return; }
    if (clientId === PLACEHOLDER_CLIENT_ID) {
      // No lookup: `id=eq._placeholder` against a uuid column is SQLSTATE
      // 22P02, which was logged in production on every client page load
      // before ClientTopBar grew the same guard.
      setClient(null);
      setResolution("unnamed");
      return;
    }
    let cancelled = false;
    setClient(null);
    setResolution("resolving");
    let supabase;
    try {
      supabase = getSupabaseClient();
    } catch (e) {
      // A missing key throws here rather than answering an error, and an
      // unconfigured browser must not be told the client does not exist.
      console.error("ClientNavProvider: no Supabase client", e);
      setResolution("unavailable");
      return;
    }
    supabase
      .from("clients")
      .select("id, client_name, entity_type, gstin, status, is_internal")
      .eq("id", clientId)
      // `.maybeSingle()`, deliberately, where the bar used `.single()`: single
      // answers an ERROR for zero rows, so "this client does not exist" and
      // "the request failed" arrive down one channel and cannot be told apart.
      // maybeSingle answers `data: null, error: null` for zero rows, which is
      // what makes `absent` and `unavailable` two states rather than a guess.
      .maybeSingle()
      .then(({ data, error }) => {
        if (cancelled) return;
        if (error) {
          console.error("ClientNavProvider: client lookup failed", error);
          setResolution("unavailable");
          return;
        }
        if (!data) { setResolution("absent"); return; }
        setClient(data as ResolvedClient);
        setResolution("resolved");
      },
      // The rejection handler is the SECOND ARGUMENT rather than a `.catch()`
      // because the builder is a PromiseLike, not a Promise, and has no
      // `.catch` to chain — the type checker says so and it is worth keeping.
      // A thrown request resolves nothing and the default state renders the
      // page, so without this a transport failure would leave every screen in
      // `resolving` for ever, which is the defect being fixed.
      (e: unknown) => {
        if (cancelled) return;
        console.error("ClientNavProvider: client lookup threw", e);
        setResolution("unavailable");
      });
    return () => { cancelled = true; };
  }, [clientId, attempt]);

  const current = resolvedFor === clientId;
  const shownClient = current ? client : null;
  const shownResolution = current ? resolution : startingResolution(clientId);
  const value: ClientNavContextValue = useMemo(
    () => ({ clientId, client: shownClient, resolution: shownResolution, reloadClient }),
    [clientId, shownClient, shownResolution, reloadClient],
  );

  return (
    <ClientNavContext.Provider value={value}>
      {children}
    </ClientNavContext.Provider>
  );
}

export function useClientNav(): ClientNavContextValue {
  const ctx = useContext(ClientNavContext);
  if (!ctx) throw new Error("useClientNav must be used within ClientNavProvider");
  return ctx;
}
