"use client";

import { useState, useEffect } from "react";
import {
  Users, Clock, AlertTriangle, FileCheck,
  Calendar, Sparkles, CheckCircle2,
  ChevronRight, X,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getSupabaseClient } from "@/lib/supabase/client";
import { getFirmId } from "@/lib/data/getFirmId";
import { useAuth } from "@/lib/auth/AuthContext";
import { cn } from "@/lib/utils";
import { toLocalISO, daysBetweenLocalISO, istToday } from "@/lib/dateMath";
import { formatDate, formatMonthYear, formatWeekdayDate, todayIstISO } from "@/lib/dates/format";
import { api } from "@/lib/api";
import { mapComplianceKpis } from "@/lib/dashboard/complianceKpis";
import { Hub } from "@/components/hub/Hub";
import { FirstRunChecklist } from "@/components/onboarding/FirstRunChecklist";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { LoadingRegion } from "@/components/ui/skeleton";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";

// ─── Types ───────────────────────────────────────────────────────────────────

interface KPIs {
  totalClients: number;
  pendingTasks: number;
  filingsDueThisMonth: number;
  overdueFilings: number;
}

interface RecentClient {
  id: string;
  client_name: string;
  gstin: string | null;
  entity_type: string | null;
}

interface RecentTask {
  id: string;
  title: string;
  due_date: string | null;
  status: string | null;
  client_name: string | null;
}

interface UpcomingDeadline {
  name: string;
  date: string;
  daysLeft: number;
}

// ─── Deadline generator ───────────────────────────────────────────────────────
// CGST Act §39 — GSTR-1 due 11th; GSTR-3B due 20th of following month
// IT Act §139 — ITR due 31 July, 31 August or 31 October by Explanation 2 (the server decides); §208 — advance tax instalments
// CGST Act §44 — GSTR-9 annual 31st December
// Rule 31A(2) — TDS return Q1 31 Jul, Q2 31 Oct, Q3 31 Jan, Q4 31 May (not the month after the quarter)
function getUpcomingDeadlines(today: Date): UpcomingDeadline[] {
  const year = today.getFullYear();
  const month = today.getMonth();
  const deadlines: { name: string; date: Date }[] = [];

  for (let offset = -1; offset <= 2; offset++) {
    let m = month + offset;
    let y = year;
    while (m < 0) { m += 12; y--; }
    while (m > 11) { m -= 12; y++; }
    const gstr1Month = m + 1 > 11 ? 0 : m + 1;
    const gstr1Year = m + 1 > 11 ? y + 1 : y;
    const monthLabel = formatMonthYear(toLocalISO(new Date(y, m, 1)));
    deadlines.push({ name: `GSTR-1 (${monthLabel})`, date: new Date(gstr1Year, gstr1Month, 11) });
    deadlines.push({ name: `GSTR-3B (${monthLabel})`, date: new Date(gstr1Year, gstr1Month, 20) });
  }

  const fyStart = month >= 3 ? year : year - 1;
  deadlines.push({ name: "Advance Tax — 1st (15%)", date: new Date(fyStart, 5, 15) });
  deadlines.push({ name: "Advance Tax — 2nd (45%)", date: new Date(fyStart, 8, 15) });
  deadlines.push({ name: "Advance Tax — 3rd (75%)", date: new Date(fyStart, 11, 15) });
  deadlines.push({ name: "Advance Tax — Final (100%)", date: new Date(fyStart + 1, 2, 15) });
  deadlines.push({ name: "GSTR-9 Annual Return", date: new Date(year, 11, 31) });
  const fyYear = month >= 3 ? year : year - 1;
  deadlines.push({ name: "TDS Return Q1", date: new Date(fyYear, 6, 31) });
  deadlines.push({ name: "TDS Return Q2", date: new Date(fyYear, 9, 31) });
  deadlines.push({ name: "TDS Return Q3", date: new Date(fyYear + 1, 0, 31) });
  deadlines.push({ name: "TDS Return Q4", date: new Date(fyYear + 1, 4, 31) });
  // Only the 31 July case of Explanation 2 to §139(1): a company or an audited assessee is 31 October and, from FY 2025-26, an unaudited
  // business 31 August, so the label says which case this is (the whole list moving to the server is POST-A-635).
  deadlines.push({ name: "ITR (31 July case: no business income)", date: new Date(fyYear + 1, 6, 31) });

  // Both operands here were locally-built Dates, so the arithmetic was right —
  // but it was right by construction, not by rule, and nothing said so. The
  // shared helper takes calendar dates on both sides and cannot be handed a
  // live instant by mistake.
  const todayISO = todayIstISO();
  return deadlines
    .map((d) => ({
      name: d.name,
      date: toLocalISO(d.date),
      daysLeft: daysBetweenLocalISO(todayISO, toLocalISO(d.date)) ?? 0,
    }))
    .filter((d) => d.daysLeft >= 0)
    .sort((a, b) => a.daysLeft - b.daysLeft)
    .slice(0, 6);
}

function getGreeting(fullName: string | null, email: string): string {
  const hour = new Date().getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const name = fullName
    ? fullName.trim().split(" ")[0]
    : email.split("@")[0].replace(/[._]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return `${greeting}, ${name}`;
}

function Skeleton({ className }: { className?: string }) {
  return <div className={cn("skeleton-shimmer rounded-md", className)} />;
}

// The ink on each surface is the state token's own, which clears WCAG 1.4.3 (problem 5.30:1, attention 4.51:1,
// ready on its surface above 4.5:1). The 600-weight Tailwind inks this used — emerald-600 on emerald-50 is
// 3.57:1, red-600 on red-50 4.41:1, amber-600 on amber-50 about 3:1 — did not, which the accessibility scan
// of the walk (frontend_ux-03) found on the dashboard, a screen that fails outright.
function DeadlineBadge({ daysLeft }: { daysLeft: number }) {
  if (daysLeft === 0) return (
    <span className="text-2xs px-2 py-0.5 rounded-full bg-state-problem-surface text-state-problem font-bold ring-1 ring-state-problem-border">Today</span>
  );
  if (daysLeft <= 3) return (
    <span className="text-2xs px-2 py-0.5 rounded-full bg-state-problem-surface text-state-problem font-semibold">{daysLeft}d</span>
  );
  if (daysLeft <= 7) return (
    <span className="text-2xs px-2 py-0.5 rounded-full bg-state-attention-surface text-state-attention font-semibold">{daysLeft}d</span>
  );
  if (daysLeft <= 14) return (
    <span className="text-2xs px-2 py-0.5 rounded-full bg-yellow-50 text-yellow-700 font-medium">{daysLeft}d</span>
  );
  return (
    <span className="text-2xs px-2 py-0.5 rounded-full bg-state-ready-surface text-state-ready font-medium">{daysLeft}d</span>
  );
}

const STATUS_CONFIG: Record<string, { label: string; color: string }> = {
  completed:       { label: "Done",        color: "text-state-ready bg-state-ready-surface" },
  in_progress:     { label: "In Progress", color: "text-state-working bg-state-working-surface" },
  todo:            { label: "To Do",       color: "text-ps-label bg-ps-muted" },
  review_required: { label: "Review",      color: "text-state-attention bg-state-attention-surface" },
  waiting_client:  { label: "Waiting",     color: "text-state-waiting bg-state-waiting-surface" },
};

function StatusBadge({ status }: { status: string | null }) {
  const s = status ?? "todo";
  const cfg = STATUS_CONFIG[s] ?? STATUS_CONFIG.todo;
  return (
    <span className={cn("text-2xs px-2 py-0.5 rounded-full font-medium", cfg.color)}>
      {cfg.label}
    </span>
  );
}

// ─── Main ─────────────────────────────────────────────────────────────────────
export default function DashboardContent() {
  const { user, fullName } = useAuth();
  const supabase = getSupabaseClient();
  const router = useRouter();

  const [kpis, setKpis] = useState<KPIs | null>(null);
  const [recentClients, setRecentClients] = useState<RecentClient[] | null>(null);
  const [recentTasks, setRecentTasks] = useState<RecentTask[] | null>(null);
  const [loading, setLoading] = useState(true);
  // M17: a failed load previously zeroed every KPI and emptied both lists with
  // no signal — indistinguishable from a genuinely empty firm ("0 Clients / All
  // caught up"). Track the failure so we can surface a retryable banner instead
  // of presenting stale zeros as truth. reloadKey re-runs the effect on Retry.
  const [loadFailed, setLoadFailed] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const today = istToday();                                  // India's day (POST-A-404), not the browser's
  const upcomingDeadlines = getUpcomingDeadlines(today);

  // The onboarding completion redirect still lands here with ?welcome=1. It used to switch
  // on a welcome card that appeared once and was gone for good; the first-run checklist
  // below replaces it and shows on its own account, so the param means nothing now and is
  // only cleared from the address bar.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    if (params.get("welcome") === "1") {
      params.delete("welcome");
      const clean = params.toString() ? `?${params}` : window.location.pathname;
      window.history.replaceState({}, "", clean);
    }
  }, []);

  useEffect(() => {
    if (!user) return;
    async function load() {
      setLoading(true);
      setLoadFailed(false);
      try {
        // lib/data/getFirmId is the one firm-id lookup, and it caches for five
        // minutes; this used to be one of twelve hand-rolled copies. It THROWS
        // where this screen wants a null — an unprovisioned user gets the empty
        // dashboard below, not an error — so the throw is caught here rather
        // than the helper being made to return null for everyone.
        const firmId: string | null = await getFirmId().catch(() => null);
        if (!firmId) {
          setKpis({ totalClients: 0, pendingTasks: 0, filingsDueThisMonth: 0, overdueFilings: 0 });
          setRecentClients([]); setRecentTasks([]); setLoading(false); return;
        }

        const { data: firmMeta } = await supabase.from("firms").select("name").eq("id", firmId).maybeSingle();
        if (!firmMeta?.name) { router.replace("/onboarding"); return; }

        const [
          { count: totalClients },
          { count: pendingCount },
          { data: clientsData },
          { data: tasksRaw },
          complianceResp,
        ] = await Promise.all([
          supabase.from("clients").select("id", { count: "exact", head: true }).eq("firm_id", firmId).eq("is_internal", false),
          supabase.from("tasks").select("id", { count: "exact", head: true }).eq("firm_id", firmId).neq("status", "completed"),
          supabase.from("clients").select("id, client_name, gstin, entity_type").eq("firm_id", firmId).eq("is_internal", false).order("created_at", { ascending: false }).limit(5),
          supabase.from("tasks").select("id, title, due_date, status, clients(client_name)").eq("firm_id", firmId).order("created_at", { ascending: false }).limit(6),
          // H13: pulls from the SAME authoritative aggregation the Compliance
          // workspace uses (compliance_obligation_service.aggregate_dashboard,
          // IST-aware, canonical compliance_records) — previously this queried
          // the legacy `compliance_entries` view directly with UTC dates, which
          // silently disagreed with the workspace's counts.
          api.complianceOps.dashboard(),
        ]);

        const { filingsDueThisMonth, overdueFilings } = mapComplianceKpis(
          complianceResp as Parameters<typeof mapComplianceKpis>[0]
        );

        setKpis({
          totalClients: totalClients ?? 0,
          pendingTasks: pendingCount ?? 0,
          filingsDueThisMonth,
          overdueFilings,
        });
        setRecentClients((clientsData as RecentClient[]) ?? []);
        setRecentTasks(
          ((tasksRaw ?? []) as unknown as Array<{
            id: string; title: string; due_date: string | null;
            status: string | null; clients: { client_name: string } | null;
          }>).map((t): RecentTask => ({
            id: t.id,
            title: t.title,
            due_date: t.due_date,
            status: t.status,
            client_name: t.clients?.client_name ?? null,
          }))
        );
      } catch {
        setKpis({ totalClients: 0, pendingTasks: 0, filingsDueThisMonth: 0, overdueFilings: 0 });
        setRecentClients([]); setRecentTasks([]);
        setLoadFailed(true);
      } finally {
        setLoading(false);
      }
    }
    load();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, reloadKey]);

  const greeting = user?.email ? getGreeting(fullName, user.email) : "Good day";
  const dateLabel = formatWeekdayDate(toLocalISO(today));

  return (
    <div className="p-6 lg:p-8 max-w-7xl mx-auto space-y-6">

      {/* ── Load-failure banner (M17) ─────────────────────────────────── */}
      {/* A failed load must never read as "0 Clients / All caught up". Keep the
          KPIs on screen but make it explicit they may be stale, and offer Retry. */}
      {loadFailed && (
        <div role="alert" className="flex items-center gap-3 rounded-xl border border-state-problem-border bg-state-problem-surface px-4 py-3">
          <AlertTriangle size={16} className="text-state-problem shrink-0" />
          <p className="text-sm text-state-problem flex-1">
            Couldn&apos;t load your dashboard — please retry. The figures below may be stale.
          </p>
          <button
            onClick={() => setReloadKey((k) => k + 1)}
            className="text-xs font-medium text-state-problem underline shrink-0"
          >
            Retry
          </button>
          <button
            onClick={() => setLoadFailed(false)}
            aria-label="Dismiss"
            className="text-red-400 hover:text-red-600 shrink-0"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* ── First-run checklist (market_and_trust-16) ───────────────────────
          Replaces the welcome card that appeared once. The server computes every tick
          from the firm's own rows and says whether to show it at all; for anybody it
          is not for (not a Partner or Manager, or a firm that has done all four) it
          renders nothing. */}
      <FirstRunChecklist />

      {/* ── Header ─────────────────────────────────────────────────────── */}
      <PageHeader
        title={greeting}
        subtitle={dateLabel}
        actions={
          <Link href="/ai-assistant">
            <div className="hidden sm:flex items-center gap-2 bg-brand hover:bg-brand-dark text-white text-sm font-medium px-3.5 py-2 rounded-lg shadow-[0_4px_12px_rgba(59,130,246,0.2)] transition-colors">
              <Sparkles size={14} />
              Ask AI
            </div>
          </Link>
        }
      />

      {/* ── The hub — D1's fifteen tiles (Phase 2.2) ───────────────────────
          COMPOSED WITH THIS PAGE RATHER THAN REPLACING IT, and that is a
          decision. The plan said the hub replaces DashboardContent; reading
          the page, the three panels below — Upcoming Deadlines, Recent
          Clients, Pending Tasks — are each a tile's own destination shown in
          detail, which is a reasonable thing to have UNDER the grid rather
          than a thing to delete. The tiles go on top, nothing is lost, and
          the smoke-walk diff is additive and legible.

          What is still owed and is deliberately not in this change: those
          three panels read four tables straight over PostgREST, unpaged.
          Moving them onto the API is its own argument and its own guard. */}
      <Hub />

      {/* ── Stats Strip ─────────────────────────────────────────────────── */}
      <div className="flex items-center gap-6 py-3 px-5 bg-white rounded-xl border border-ps-border flex-wrap">
        <Link href="/clients" className="flex items-center gap-2.5 group">
          <div className="w-7 h-7 rounded-lg bg-blue-50 flex items-center justify-center">
            <Users size={13} className="text-blue-600" />
          </div>
          {loading ? <Skeleton className="h-5 w-10" /> : (
            <div>
              <span className="text-xl font-bold text-ps-ink group-hover:text-blue-600 transition-colors">{kpis?.totalClients ?? 0}</span>
              <span className="text-xs text-ps-hint ml-1.5">Clients</span>
            </div>
          )}
        </Link>
        <div className="w-px h-8 bg-ps-muted" />
        <Link href="/work" className="flex items-center gap-2.5 group">
          <div className="w-7 h-7 rounded-lg bg-state-attention-surface flex items-center justify-center">
            <Clock size={13} className="text-amber-600" />
          </div>
          {loading ? <Skeleton className="h-5 w-10" /> : (
            <div>
              <span className="text-xl font-bold text-ps-ink group-hover:text-amber-600 transition-colors">{kpis?.pendingTasks ?? 0}</span>
              <span className="text-xs text-ps-hint ml-1.5">Pending Tasks</span>
            </div>
          )}
        </Link>
        <div className="w-px h-8 bg-ps-muted" />
        <Link href="/deadlines" className="flex items-center gap-2.5 group">
          <div className="w-7 h-7 rounded-lg bg-violet-50 flex items-center justify-center">
            <FileCheck size={13} className="text-violet-600" />
          </div>
          {loading ? <Skeleton className="h-5 w-10" /> : (
            <div>
              <span className="text-xl font-bold text-ps-ink group-hover:text-violet-600 transition-colors">{kpis?.filingsDueThisMonth ?? 0}</span>
              <span className="text-xs text-ps-hint ml-1.5">Filings This Month</span>
            </div>
          )}
        </Link>
        <div className="w-px h-8 bg-ps-muted" />
        <Link href="/deadlines" className="flex items-center gap-2.5 group">
          <div className={cn("w-7 h-7 rounded-lg flex items-center justify-center", (kpis?.overdueFilings ?? 0) > 0 ? "bg-state-problem-surface" : "bg-ps-bg")}>
            <AlertTriangle size={13} className={(kpis?.overdueFilings ?? 0) > 0 ? "text-red-600" : "text-ps-disabled"} />
          </div>
          {loading ? <Skeleton className="h-5 w-10" /> : (
            <div>
              <span className={cn("text-xl font-bold transition-colors", (kpis?.overdueFilings ?? 0) > 0 ? "text-red-600" : "text-ps-ink")}>{kpis?.overdueFilings ?? 0}</span>
              <span className="text-xs text-ps-hint ml-1.5">Overdue</span>
            </div>
          )}
        </Link>
        {/* The "Demo Filed" KPI is gone with the browser-side simulation it
            counted (see app/deadlines/page.tsx). demo_filings has no writer
            now, so the card could only ever have read zero. */}
      </div>

      {/* ── Three-column Briefing Grid ──────────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">

        {/* Column 1: Upcoming Deadlines */}
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden">
          <div className="flex items-center justify-between px-5 py-4 border-b border-ps-border">
            <div className="flex items-center gap-2.5">
              <div className="w-7 h-7 rounded-lg bg-state-attention-surface flex items-center justify-center">
                <Calendar size={14} className="text-amber-600" />
              </div>
              <h2 className="text-sm font-semibold text-ps-ink">Upcoming Deadlines</h2>
            </div>
            <Link href="/deadlines" className="text-xs text-blue-600 hover:text-blue-500 font-medium flex items-center gap-1 transition-colors">
              View all <ChevronRight size={12} />
            </Link>
          </div>
          <div className="divide-y divide-ps-border">
            {upcomingDeadlines.map((d) => (
              <Link key={d.name + d.date} href="/deadlines">
                <div className="flex items-center justify-between px-5 py-3.5 hover:bg-ps-bg transition-colors">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className={cn(
                      "w-1.5 h-1.5 rounded-full shrink-0",
                      d.daysLeft === 0 ? "bg-red-400" :
                      d.daysLeft <= 3 ? "bg-red-400" :
                      d.daysLeft <= 7 ? "bg-amber-400" :
                      "bg-emerald-400"
                    )} />
                    <div className="min-w-0">
                      <p className="text-sm text-ps-ink font-medium truncate">{d.name}</p>
                      <p className="text-2xs text-ps-hint mt-0.5">
                        {formatDate(d.date)}
                      </p>
                    </div>
                  </div>
                  <DeadlineBadge daysLeft={d.daysLeft} />
                </div>
              </Link>
            ))}
          </div>
        </div>

        {/* Column 2: Recent Clients */}
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden">
          <div className="flex items-center justify-between px-5 py-4 border-b border-ps-border">
            <div className="flex items-center gap-2.5">
              <div className="w-7 h-7 rounded-lg bg-blue-50 flex items-center justify-center">
                <Users size={14} className="text-blue-600" />
              </div>
              <h2 className="text-sm font-semibold text-ps-ink">Recent Clients</h2>
            </div>
            <Link href="/clients" className="text-xs text-blue-600 hover:text-blue-500 font-medium flex items-center gap-1 transition-colors">
              View all <ChevronRight size={12} />
            </Link>
          </div>
          <div className="divide-y divide-ps-border">
            {loading ? (
              <LoadingRegion label="Loading recent clients" noticeClassName="px-5">
                <div className="divide-y divide-ps-border">
                  {Array.from({ length: 5 }).map((_, i) => (
                    <div key={i} className="flex items-center gap-3 px-5 py-3.5">
                      <Skeleton className="h-8 w-8 rounded-full" />
                      <div className="flex-1 space-y-1.5">
                        <Skeleton className="h-3.5 w-36" />
                        <Skeleton className="h-3 w-24" />
                      </div>
                    </div>
                  ))}
                </div>
              </LoadingRegion>
            ) : recentClients && recentClients.length > 0 ? (
              recentClients.map((c) => (
                <Link key={c.id} href={`/clients/${c.id}`}>
                  <div className="flex items-center gap-3 px-5 py-3.5 hover:bg-ps-bg transition-colors">
                    <div className="w-8 h-8 rounded-full bg-blue-50 border border-blue-500/20 flex items-center justify-center text-blue-600 text-2xs font-bold shrink-0">
                      {c.client_name.slice(0, 2).toUpperCase()}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-semibold text-ps-ink truncate">{c.client_name}</p>
                      {c.gstin && <p className="text-2xs text-ps-hint font-mono">{c.gstin}</p>}
                    </div>
                    {c.entity_type && (
                      <span className="text-2xs px-2 py-0.5 rounded-full bg-ps-muted text-ps-label font-medium shrink-0">
                        {c.entity_type}
                      </span>
                    )}
                  </div>
                </Link>
              ))
            ) : (
              <EmptyState
                icon={<Users size={28} />}
                className="py-10"
                title="No clients yet"
                description="Clients are the businesses and people whose books, returns and payroll you run here."
                action={
                  <EmptyStateActions>
                    <EmptyStateAction requires={["client", "write"]} label="Add your first client" href="/clients" />
                  </EmptyStateActions>
                }
              />
            )}
          </div>
        </div>

        {/* Column 3: Pending Tasks */}
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden">
          <div className="flex items-center justify-between px-5 py-4 border-b border-ps-border">
            <div className="flex items-center gap-2.5">
              <div className="w-7 h-7 rounded-lg bg-state-attention-surface flex items-center justify-center">
                <Clock size={14} className="text-amber-600" />
              </div>
              <h2 className="text-sm font-semibold text-ps-ink">Pending Tasks</h2>
            </div>
            <Link href="/work" className="text-xs text-blue-600 hover:text-blue-500 font-medium flex items-center gap-1 transition-colors">
              View all <ChevronRight size={12} />
            </Link>
          </div>
          <div className="divide-y divide-ps-border">
            {loading ? (
              <LoadingRegion label="Loading pending tasks" noticeClassName="px-5">
                <div className="divide-y divide-ps-border">
                  {Array.from({ length: 5 }).map((_, i) => (
                    <div key={i} className="flex items-center gap-3 px-5 py-3.5">
                      <Skeleton className="h-4 w-4 rounded-full" />
                      <div className="flex-1 space-y-1.5">
                        <Skeleton className="h-3.5 w-48" />
                        <Skeleton className="h-3 w-28" />
                      </div>
                      <Skeleton className="h-5 w-16 rounded-full" />
                    </div>
                  ))}
                </div>
              </LoadingRegion>
            ) : recentTasks && recentTasks.length > 0 ? (
              recentTasks.filter(t => t.status !== "completed").map((t) => (
                <div key={t.id} className="flex items-center gap-3 px-5 py-3.5 hover:bg-ps-bg transition-colors">
                  <div className={cn(
                    "w-1.5 h-1.5 rounded-full shrink-0 mt-0.5",
                    t.status === "in_progress" ? "bg-blue-400" :
                    t.status === "review_required" ? "bg-amber-400" :
                    t.status === "waiting_client" ? "bg-state-waiting" :
                    "bg-gray-300"
                  )} />
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-ps-ink truncate">{t.title}</p>
                    <div className="flex items-center gap-1.5 mt-0.5">
                      {t.client_name && <span className="text-2xs text-ps-hint truncate">{t.client_name}</span>}
                      {t.due_date && (
                        <span className="text-2xs text-ps-disabled">
                          · {formatDate(t.due_date)}
                        </span>
                      )}
                    </div>
                  </div>
                  <StatusBadge status={t.status} />
                </div>
              ))
            ) : (
              <div className="px-5 py-10 text-center">
                <CheckCircle2 size={24} className="text-gray-300 mx-auto mb-2" />
                <p className="text-sm text-ps-hint">All caught up</p>
                <Link href="/work" className="text-xs text-blue-600 font-medium mt-1 inline-block">View work queue →</Link>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
