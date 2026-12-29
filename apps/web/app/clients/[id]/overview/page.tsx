"use client";
import { FigureTile, type FigureTone } from "@/components/ui/figure-tile";

import { useEffect, useState } from "react";
import { Mail, Phone, MapPin, Calendar, TrendingUp, CheckSquare, Shield, AlertTriangle, AlertCircle, Info } from "lucide-react";
import { getClient } from "@/lib/data/clients";
import { countOpenTasksForClient } from "@/lib/data/tasks";
import { getComplianceCalendar, getObligationNames, obligationName, seedComplianceCalendar } from "@/lib/data/compliance";
import { getFirmId } from "@/lib/data/getFirmId";
import { getOrCalculateClientHealth, deriveHealthAlerts, DIMENSION_LABELS, type ClientHealth, type HealthAlert } from "@/lib/services/health-score-compute";
import { ClientTimeline } from "@/components/ClientTimeline";
import { ClientInstructions } from "@/components/knowledge/ClientInstructions";
import { HealthBadge } from "@/components/HealthBadge";
import { scoreBarClass } from "@/lib/health/vocabulary";
import type { Client } from "@/lib/types";
import type { ComplianceEntry } from "@/lib/data/compliance";
import { formatDate, ENTITY_TYPE_LABELS } from "@/lib/services/formatting";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { GratuityNotice } from "@/components/year-end/GratuityNotice";
import { Hub } from "@/components/hub/Hub";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { Skeleton, SkeletonText, MetricCardSkeleton, TimelineSkeleton, LoadingRegion } from "@/components/ui/skeleton";

import { daysBetweenLocalISO } from "@/lib/dateMath";
import { todayIstISO } from "@/lib/dates/format";
import { isOverdue, isUpcoming } from "@/lib/compliance/overdue";
export default function OverviewPage() {
  const { clientId } = useClientNav();
  // The activity feed is the only thing on this page scoped to a year, so
  // the year is chosen on the feed rather than over the whole screen.
  const [financialYear, setFinancialYear] = useState(getCurrentFinancialYear());
  const [client, setClient] = useState<Client | null>(null);
  // null = the count could not be read (shown as a failed load), never zero.
  const [openTaskCount, setOpenTaskCount] = useState<number | null>(null);
  const [compliance, setCompliance] = useState<ComplianceEntry[]>([]);
  // The Upcoming list names each obligation from the server's one list (POST-A-687), not by its stored key.
  const [names, setNames] = useState<Record<string, string>>({});
  const [health, setHealth] = useState<ClientHealth | null>(null);
  const [alerts, setAlerts] = useState<HealthAlert[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // M17: the per-fetch `.catch(() => [])` fallbacks below silently degrade a
  // failed tasks/compliance/health load into "0 open tasks / 0 overdue filings"
  // and drop the Health card — reassuring, and wrong. Track whether any of them
  // actually failed so we can show a retryable error instead of stale zeros.
  const [loadFailed, setLoadFailed] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      setLoadFailed(false);
      try {
        // Every one of these is independent of the others — firing them
        // together instead of as a waterfall matters a lot here: the health
        // score fetch/calculate is the single heaviest call in the app (a
        // full 7-dimension server-side aggregation when nothing is cached
        // yet, e.g. a client's first visit), and it used to run dead LAST,
        // paying for its own latency on top of everything before it. Same
        // for the compliance calendar's first-visit seed step. Running them
        // concurrently drops the critical path from "sum of every step" to
        // roughly "the slowest single step".
        let anyFailed = false;
        const [c, t, firmId, comp0, health] = await Promise.all([
          getClient(clientId),
          countOpenTasksForClient(clientId).catch(() => { anyFailed = true; return null; }),
          getFirmId().catch(() => { anyFailed = true; return null; }),
          getComplianceCalendar(clientId).catch(() => { anyFailed = true; return [] as ComplianceEntry[]; }),
          getOrCalculateClientHealth(clientId).catch(() => { anyFailed = true; return null; }),
        ]);
        if (cancelled) return;
        setClient(c);
        setOpenTaskCount(t);
        if (health) {
          setHealth(health);
          setAlerts(deriveHealthAlerts(health));
        }

        // Seed the compliance calendar only if this really is a first visit
        // (still empty after the concurrent fetch above) — this write-then-
        // refetch pair genuinely must be sequential (it needs to know the
        // calendar was empty, and firmId, before deciding to seed at all).
        let comp = comp0;
        if (comp.length === 0 && firmId) {
          await seedComplianceCalendar(clientId).catch(() => undefined);
          comp = await getComplianceCalendar(clientId).catch(() => { anyFailed = true; return [] as ComplianceEntry[]; });
        }
        if (cancelled) return;
        setCompliance(comp);
        setLoadFailed(anyFailed);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load client");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
    // apex-overview-practice-07: `financialYear` used to be a dependency here
    // although nothing in this effect's body reads it — `ClientTimeline`
    // below already takes it as its own prop and loads its own feed on
    // change. Depending on it made changing the Activity FY picker re-run
    // this WHOLE fetch (client, tasks, compliance calendar, health score —
    // the heaviest call in the app), dropping all fifteen hub tiles' data
    // back to a skeleton for several seconds to satisfy a feed that did not
    // need any of it reloaded.
  }, [clientId, reloadKey]);
  // The names of the obligations, read once (POST-A-687); kept after the load effect above, which the overview's guard reads first.
  useEffect(() => { let live = true; getObligationNames().then((n) => { if (live) setNames(n); }); return () => { live = false; }; }, []);

  const today = todayIstISO();
  const overdueFiling = compliance.filter((c) => isOverdue(c, today));
  const filedCount = compliance.filter((c) => c.filing_status === "filed").length;
  // apex-overview-practice-07(a): loading/error/loadFailed/no-client used to
  // be EARLY RETURNS for the whole page, which is what put `<Hub>` behind
  // them — Hub's own fetch has nothing to do with client/tasks/compliance/
  // health, so gating it on their `Promise.all` meant all fifteen hub tiles
  // sat on a skeleton for however long the slowest of those four unrelated
  // calls took (the health score calculation is the single heaviest request
  // in the app). Turned into ordinary conditionals over a persistent layout
  // instead, so Hub mounts and starts its own request the moment `clientId`
  // resolves, regardless of how the rest of this page is doing.
  const bodyState: "loading" | "error" | "loadFailed" | "notFound" | "ready" =
    loading ? "loading" : error ? "error" : loadFailed ? "loadFailed" : !client ? "notFound" : "ready";

  return (
    <div className="flex h-full overflow-hidden">
      {/* ── Main feed (left) ─────────────────────────────────── */}
      <div className="flex-1 overflow-y-auto p-5 space-y-4 min-w-0">

        {/* ── The hub at CLIENT scope — D1's fifteen, minus the three that
             are questions about the FIRM (Phase 2.2). Same component and the
             same one request as the firm hub; `clientId` is the SCOPE, not a
             filter, so every figure below is this client's alone. Mounted
             UNCONDITIONALLY (apex-overview-practice-07(a)) — it fetches on
             its own and must not wait for the rest of this page. */}
        <GratuityNotice clientId={clientId} />
        <Hub clientId={clientId} />

        {bodyState === "loading" && <OverviewBodySkeleton />}
        {bodyState === "error" && <div className="text-state-problem text-sm">{error}</div>}
        {bodyState === "loadFailed" && (
          <div className="flex items-center justify-between gap-4 rounded-lg border border-state-problem-border bg-state-problem-surface px-5 py-4 text-sm text-state-problem">
            <span>Couldn&apos;t load this client&apos;s overview — the request failed or timed out. Some figures may be incomplete, so they aren&apos;t shown.</span>
            <button
              onClick={() => setReloadKey((k) => k + 1)}
              className="shrink-0 text-xs font-medium text-state-problem underline"
            >
              Retry
            </button>
          </div>
        )}
        {bodyState === "notFound" && <div className="text-ps-hint text-sm">Client not found.</div>}
        {bodyState === "ready" && client && (
          <>
            {/* Pinned client instructions (Amendment v1.1 FR-KB-02) */}
            <ClientInstructions clientId={clientId} pinnedOnly />

            {/* Stat strip */}
            <div className="grid grid-cols-3 gap-3">
              <StatCard
                icon={<CheckSquare size={14} className="text-brand" />}
                label="Open Tasks"
                value={openTaskCount}
                accent={(openTaskCount ?? 0) > 0 ? "brand" : "neutral"}
              />
              <StatCard
                icon={<Shield size={14} className={overdueFiling.length > 0 ? "text-state-problem" : "text-ps-hint"} />}
                label="Overdue Filings"
                value={overdueFiling.length}
                accent={overdueFiling.length > 0 ? "problem" : "neutral"}
              />
              <StatCard
                icon={<TrendingUp size={14} className="text-state-ready" />}
                label="Filed This FY"
                value={filedCount}
                accent="neutral"
              />
            </div>

            {/* Timeline */}
            <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
              <div className="flex items-center justify-between mb-3">
                <p className="text-2xs font-semibold uppercase tracking-widest text-ps-hint">
                  Activity
                </p>
                <FinancialYearPicker value={financialYear} onChange={setFinancialYear} ariaLabel="Activity financial year" />
              </div>
              <ClientTimeline clientId={clientId} financialYear={financialYear} />
            </div>
          </>
        )}
      </div>

      {/* ── Right sidebar ───────────────────────────────────── */}
      {bodyState === "loading" && (
        <LoadingRegion label="Loading the client summary" className="w-[240px] p-4 space-y-4 hidden lg:block">
          <div className="bg-white rounded-xl border border-ps-border p-3 space-y-2 shadow-sm">
            <Skeleton className="h-2.5 w-24" />
            <Skeleton className="h-5 w-14" />
            <div className="space-y-1.5 mt-1">
              {[...Array(3)].map((_, i) => (
                <Skeleton key={i} className="h-2 w-full" />
              ))}
            </div>
          </div>
          <div className="bg-white rounded-xl border border-ps-border p-3 space-y-2 shadow-sm">
            <Skeleton className="h-2.5 w-16" />
            <SkeletonText lines={4} />
          </div>
        </LoadingRegion>
      )}
      {bodyState === "ready" && client && (
      <div className="w-[240px] shrink-0 border-l border-ps-border overflow-y-auto p-4 space-y-4 hidden lg:block">
        {/* Health Alerts */}
        {alerts.length > 0 && (
          <div className="space-y-1">
            {alerts.map((alert, i) => {
              const Icon = alert.severity === "critical" ? AlertCircle
                : alert.severity === "warning" ? AlertTriangle : Info;
              const colors = alert.severity === "critical"
                ? "bg-state-problem-surface border-state-problem-border text-state-problem"
                : alert.severity === "warning"
                ? "bg-state-attention-surface border-state-attention-border text-state-attention"
                : "bg-brand-surface border-brand-light text-brand";
              return (
                <div key={i} className={`rounded-lg border px-2.5 py-2 flex items-start gap-2 ${colors}`}>
                  <Icon size={11} className="shrink-0 mt-0.5" />
                  <div>
                    <p className="text-3xs font-semibold">{alert.dimension}</p>
                    <p className="text-3xs leading-snug">{alert.message}</p>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Health score */}
        {health && (
          <div className="bg-white rounded-xl border border-ps-border p-3 space-y-2 shadow-sm">
            <p className="text-3xs font-semibold uppercase tracking-widest text-ps-hint">
              Health Score
            </p>
            <div className="flex items-center gap-2">
              <HealthBadge score={health.overall_score} size="md" showLabel trend={health.trend}
                           grade={health.grade} href={`/clients/${clientId}/health/`} />
            </div>
            <div className="space-y-1.5 mt-1">
              {Object.entries(health.dimensions ?? {}).map(([key, dim]) => (
                <ScoreRow key={key} label={DIMENSION_LABELS[key] ?? key} value={dim.score} />
              ))}
            </div>
          </div>
        )}

        {/* Client info */}
        <div className="bg-white rounded-xl border border-ps-border p-3 space-y-2 shadow-sm">
          <p className="text-3xs font-semibold uppercase tracking-widest text-ps-hint">
            Client
          </p>
          <p className="text-sm font-semibold text-ps-ink leading-snug">{client.client_name}</p>
          <p className="text-3xs text-ps-hint">
            {ENTITY_TYPE_LABELS[client.entity_type] ?? client.entity_type}
          </p>
          <div className="space-y-1.5 pt-1 border-t border-ps-border">
            {client.pan && (
              <InfoRow label="PAN" value={client.pan} mono />
            )}
            {client.gstin && (
              <InfoRow label="GSTIN" value={client.gstin} mono />
            )}
            {client.email && (
              <div className="flex items-center gap-1.5 text-2xs text-ps-label">
                <Mail size={11} className="shrink-0" />
                <span className="truncate">{client.email}</span>
              </div>
            )}
            {client.mobile && (
              <div className="flex items-center gap-1.5 text-2xs text-ps-label">
                <Phone size={11} className="shrink-0" />
                <span>{client.mobile}</span>
              </div>
            )}
            {client.city && (
              <div className="flex items-center gap-1.5 text-2xs text-ps-label">
                <MapPin size={11} className="shrink-0" />
                <span>{client.city}{client.state ? `, ${client.state}` : ""}</span>
              </div>
            )}
            {client.gst_filing_frequency && (
              <div className="flex items-center gap-1.5 text-2xs text-ps-label">
                <Calendar size={11} className="shrink-0" />
                <span>GST: {client.gst_filing_frequency}</span>
              </div>
            )}
          </div>
        </div>

        {/* Upcoming deadlines */}
        {compliance.filter((c) => isUpcoming(c, today)).length > 0 && (
          <div className="bg-white rounded-xl border border-ps-border p-3 space-y-2 shadow-sm">
            <p className="text-3xs font-semibold uppercase tracking-widest text-ps-hint">
              Upcoming
            </p>
            <div className="space-y-2">
              {compliance
                .filter((c) => isUpcoming(c, today))
                .slice(0, 4)
                .map((c) => (
                  <div key={c.id} className="flex items-center justify-between gap-2">
                    <p className="text-2xs text-ps-label truncate">{obligationName(names, c.compliance_type)}</p>
                    <p className={`text-3xs font-mono shrink-0 ${
                      daysUntil(c.due_date) <= 7 ? "text-state-attention" : "text-ps-label"
                    }`}>
                      {formatDate(c.due_date)}
                    </p>
                  </div>
                ))}
            </div>
          </div>
        )}
      </div>
      )}
    </div>
  );
}

// Whole days from today to `dateStr`, both anchored to local midnight.
// `new Date("2026-09-30")` is UTC midnight and Date.now() is a live instant, so
// in IST the two are 5:30 apart: between 00:00 and 05:30 this read one day too
// many, and it is a number shown on a client's own overview.
function daysUntil(dateStr: string): number {
  return daysBetweenLocalISO(todayIstISO(), String(dateStr).slice(0, 10)) ?? 0;
}

function StatCard({
  icon, label, value, accent,
}: {
  icon: React.ReactNode;
  label: string;
  /** null = not read; shown as a dash, never as zero. */
  value: number | null;
  accent: "brand" | "problem" | "neutral";
}) {
  const known = value ?? 0;
  // The bar says what the card used to say by its tint: navy for open work, red for a filing overdue, nothing for a nil.
  const tone: FigureTone | undefined = accent === "brand" && known > 0 ? "brand" : accent === "problem" && known > 0 ? "problem" : undefined;
  return <FigureTile icon={icon} label={label} value={value ?? "—"} tone={tone} className="p-3" />;
}

function ScoreRow({ label, value }: { label: string; value: number }) {
  const pct = Math.min(100, value);
  // The colour of the score's own grade, as the health page draws the same dimension: this row used to keep a ladder of its own
  // (green from 80, yellow from 60, orange from 40), so a 78 was yellow here and "Good" blue on the health page.
  const color = scoreBarClass(value);
  return (
    <div className="space-y-0.5">
      <div className="flex items-center justify-between">
        <span className="text-3xs text-ps-label">{label}</span>
        <span className="text-3xs font-semibold tabular-nums text-ps-ink">
          {value}
        </span>
      </div>
      <div className="h-1 rounded-full bg-ps-border overflow-hidden">
        <div
          className={`h-full rounded-full transition-all ${color}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

function InfoRow({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex items-start gap-1.5">
      <span className="text-3xs text-ps-hint mt-0.5 shrink-0 w-10">{label}</span>
      <span className={`text-2xs text-ps-label break-all ${mono ? "font-mono" : ""}`}>{value}</span>
    </div>
  );
}

// apex-overview-practice-07(a): renamed from OverviewSkeleton and shrunk to
// just the main feed's own content — <Hub> now mounts unconditionally above
// this (it has its own, separate skeleton state) rather than being held
// behind a full-page skeleton, and the sidebar's loading state is rendered
// inline beside its real content further down rather than duplicated here.
function OverviewBodySkeleton() {
  return (
    <LoadingRegion label="Loading the client overview" className="space-y-4">
      <div className="grid grid-cols-3 gap-3">
        {[...Array(3)].map((_, i) => (
          <MetricCardSkeleton key={i} />
        ))}
      </div>
      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <Skeleton className="h-3 w-32 mb-3" />
        <TimelineSkeleton rows={4} />
      </div>
    </LoadingRegion>
  );
}
