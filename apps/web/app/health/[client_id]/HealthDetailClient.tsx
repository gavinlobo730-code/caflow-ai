"use client";

import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useState, useEffect, useCallback } from "react";
import { usePathname } from "next/navigation";
import Link from "next/link";
import { ChevronLeft, Plus, ChevronDown, AlertTriangle } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { getSupabaseClient } from "@/lib/supabase/client";
import { formatDate } from "@/lib/dates/format";
import { Callout } from "@/components/ui/callout";
import { arrayOrEmpty } from "@/lib/api/shape";
import { selectAll } from "@/lib/supabase/selectAll";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import {
  HEALTH_DIMENSIONS, HEALTH_DIMENSION_KEYS, gradeBadgeClass, gradeOf, scoreBarClass, scoreTextClass,
  weightLabel as weightBpToLabel, type HealthDimensionKey, type HealthGrade,
} from "@/lib/health/vocabulary";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch(path: string, opts?: RequestInit) {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token ?? "";
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

// ─── Types ───────────────────────────────────────────────────────────────────

// Product Bible Chapter 16 — 7 dimensions. The keys, names and weights are
// `lib/health/vocabulary.ts`, pinned to `domain/health/scoring.py` from the
// Python side; this screen used to carry its own copy of all three.
type DimensionKey = HealthDimensionKey;

interface DimensionValue {
  score: number;
  weight: number;    // basis points (e.g. 2500 = 25%)
  weighted: number;  // integer contribution
}

type Grade = HealthGrade;

interface ClientHealthDetail {
  client_id: string;
  client_name: string;
  overall_score: number;
  grade: Grade;
  trend: string;
  dimensions: Record<DimensionKey, DimensionValue>;
  hard_override: string | null;
  hard_override_reason: string | null;
  is_critical: boolean;
  is_at_risk: boolean;
  last_calculated_at: string | null;
}

interface DimensionFactor {
  label: string;
  impact: number;
  action_label: string;
  action_url: string;
}

interface HealthHistoryRecord {
  id: string;
  overall_score: number;
  health_grade: string;
  recorded_at: string;
}

interface HealthAlert {
  id: string;
  alert_type: string;
  severity: "info" | "warning" | "critical";
  message: string;
  dimension: string | null;
  created_at: string;
  resolved_at: string | null;
}

interface HealthOverride {
  id: string;
  dimension: string;
  override_score: number;
  reason: string;
  created_by: string;
  expires_at: string | null;
  created_at: string;
  // Answered by GET /api/health/overrides. Whether an override is actually
  // replacing a score is the same rule the CALCULATION uses — an expiry the
  // browser compares itself would be a second copy of it, and this screen
  // used to present every is_active row as in force, so one that lapsed in
  // March still read as live in September.
  in_force?: boolean;
  not_in_force_because?: string | null;
  explanation?: string | null;
  computed_score?: number | null;
}

interface ApiResponse<T> {
  success: boolean;
  data: T;
  error: string | null;
}

// ─── Constants ───────────────────────────────────────────────────────────────

// Product Bible Chapter 16 — dimension display labels and weights, from the
// one vocabulary rather than a copy of it.
const DIMENSION_META: Record<DimensionKey, { label: string; weightLabel: string; description: string }> =
  Object.fromEntries(HEALTH_DIMENSIONS.map((d) => [
    d.key, { label: d.label, weightLabel: weightBpToLabel(d.weightBp), description: d.description },
  ])) as Record<DimensionKey, { label: string; weightLabel: string; description: string }>;

const DIMENSION_KEYS: DimensionKey[] = [...HEALTH_DIMENSION_KEYS];

// The weights, in basis points — needed client-side only to reconstruct legacy
// rows that predate the `dimensions` JSONB column (migration 169).
const DIMENSION_WEIGHTS_BP: Record<DimensionKey, number> =
  Object.fromEntries(HEALTH_DIMENSIONS.map((d) => [d.key, d.weightBp])) as Record<DimensionKey, number>;

// Legacy override form dimension keys mapped to new names
const OVERRIDE_DIMENSION_OPTIONS = DIMENSION_KEYS;

const SEVERITY_COLORS: Record<HealthAlert["severity"], string> = {
  info:     "bg-sev-low-surface text-sev-low",
  warning:  "bg-sev-medium-surface text-sev-medium",
  critical: "bg-sev-critical-surface text-sev-critical",
};

const EMPTY_OVERRIDE_FORM = {
  dimension: "compliance_health" as DimensionKey,
  override_score: "",
  reason: "",
  expires_at: "",
};

// ─── Helpers ─────────────────────────────────────────────────────────────────

// ─── Dimension Card ───────────────────────────────────────────────────────────

interface DimensionCardProps {
  dimKey: DimensionKey;
  value: DimensionValue;
  clientId: string;
}

function DimensionCard({ dimKey, value, clientId }: DimensionCardProps) {
  const meta = DIMENSION_META[dimKey];
  const [expanded, setExpanded] = useState(false);
  const [factors, setFactors] = useState<DimensionFactor[] | null>(null);
  const [loadingFactors, setLoadingFactors] = useState(false);
  // M17: distinguish "backend call failed" from "dimension genuinely has no
  // dragging factors". Previously both collapsed to factors=[] and rendered the
  // reassuring "healthy" message — hiding real risk behind a failed load.
  const [factorsFailed, setFactorsFailed] = useState(false);

  async function loadFactors() {
    setLoadingFactors(true);
    setFactorsFailed(false);
    try {
      const json: ApiResponse<{ factors: DimensionFactor[] }> = await apiFetch(
        `/api/health/clients/${clientId}/dimension-detail?dimension=${dimKey}`
      );
      if (json.success) {
        setFactors(json.data?.factors ?? []);
      } else {
        // success:false is only ever a backend error path — a healthy dimension
        // returns success:true with an empty factors array. Leave factors null
        // so a re-expand (or Retry) refetches rather than caching the failure.
        setFactors(null);
        setFactorsFailed(true);
      }
    } catch {
      setFactors(null);
      setFactorsFailed(true);
    } finally {
      setLoadingFactors(false);
    }
  }

  async function handleExpand() {
    if (expanded) {
      setExpanded(false);
      return;
    }
    setExpanded(true);
    if (factors !== null) return; // already loaded
    loadFactors();
  }

  const weightLabel = meta.weightLabel ?? weightBpToLabel(value.weight ?? 0);

  return (
    <Card className="bg-white border border-ps-border">
      <CardContent className="p-4">
        <button
          onClick={handleExpand}
          className="w-full text-left"
          aria-expanded={expanded}
        >
          <div className="flex items-center justify-between mb-1">
            <div className="flex items-center gap-2">
              <p className="text-xs text-ps-body font-medium">{meta.label}</p>
              <span className="text-3xs text-ps-label bg-ps-muted px-1.5 py-0.5 rounded">
                {weightLabel}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className={`text-sm font-bold ${scoreTextClass(value.score)}`}>
                {value.score}
              </span>
              <ChevronDown
                size={13}
                className={`text-ps-hint transition-transform ${expanded ? "rotate-180" : ""}`}
              />
            </div>
          </div>
          <p className="text-3xs text-ps-hint mb-2">{meta.description}</p>
          <div className="h-2 bg-ps-border rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all ${scoreBarClass(value.score)}`}
              style={{ width: `${value.score}%` }}
            />
          </div>
          <p className="text-3xs text-ps-hint mt-1">
            Weighted contribution: {value.weighted} pts
          </p>
        </button>

        {/* Factors drawer */}
        {expanded && (
          <div className="mt-3 pt-3 border-t border-ps-border">
            {loadingFactors ? (
              <LoadingRegion label="Loading the factors"><SkeletonText lines={3} /></LoadingRegion>
            ) : factorsFailed ? (
              <div className="flex items-center justify-between gap-3">
                <p className="text-xs text-state-problem">Couldn&apos;t load factors — the request failed or timed out.</p>
                <button
                  onClick={loadFactors}
                  className="text-3xs text-brand border border-brand/30 px-2 py-0.5 rounded hover:bg-brand-light/20 whitespace-nowrap"
                >
                  Retry
                </button>
              </div>
            ) : !factors || factors.length === 0 ? (
              <p className="text-xs text-ps-hint">No dragging factors — this dimension is healthy.</p>
            ) : (
              <ul className="space-y-2">
                {factors.map((f, i) => (
                  <li key={i} className="flex items-start justify-between gap-3">
                    <div className="flex-1">
                      <p className="text-xs text-ps-body">{f.label}</p>
                      <span className="text-3xs text-state-problem font-medium">{f.impact} pts</span>
                    </div>
                    <a
                      href={f.action_url}
                      className="text-3xs text-brand border border-brand/30 px-2 py-0.5 rounded hover:bg-brand-light/20 whitespace-nowrap"
                    >
                      {f.action_label}
                    </a>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// ─── Main Component ───────────────────────────────────────────────────────────

function getClientIdFromLocation(): string {
  if (typeof window === "undefined") return "";
  const m = window.location.pathname.match(/^\/health\/([^/]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

export default function ClientHealthDetailPage() {
  const mayScore = usePermissions().can("client", "write");
  // NOT useParams(): apps/web is a static export and the Pages Function
  // serves the pre-rendered "_placeholder" HTML for every real /health/{id}
  // URL (see lib/edge/sectionPages.ts), so useParams().client_id is the
  // literal string "_placeholder" — every select below then filtered a uuid
  // column on it and the page showed "Failed to load" instead of the client.
  // window.location.pathname is always the real browser URL; usePathname() is
  // only a re-run trigger, since its own value is the placeholder segment.
  // This route is outside the /clients/[id] pages, so there is no ClientNavProvider
  // to borrow — same fix as lib/workspace/ClientNavContext.tsx, done locally.
  const pathname = usePathname();
  const [clientId, setClientId] = useState<string>(getClientIdFromLocation);
  useEffect(() => { setClientId(getClientIdFromLocation()); }, [pathname]);

  const [health, setHealth] = useState<ClientHealthDetail | null>(null);
  const [history, setHistory] = useState<HealthHistoryRecord[]>([]);
  const [alerts, setAlerts] = useState<HealthAlert[]>([]);
  const [overrides, setOverrides] = useState<HealthOverride[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [overrideModalOpen, setOverrideModalOpen] = useState(false);
  const [overrideForm, setOverrideForm] = useState(EMPTY_OVERRIDE_FORM);
  const [savingOverride, setSavingOverride] = useState(false);
  const [overrideSaveError, setOverrideSaveError] = useState<string | null>(null);
  // An override with no expiry stays in force until somebody removes it: text that is not a date read as blank, so an override meant to lapse
  // on a date was recorded to last for ever (frontend_ux-19). The box is only on the page while the modal is open.
  const overrideDates = useDateProblems();
  const [removingOverride, setRemovingOverride] = useState<string | null>(null);

  const loadOverrides = useCallback(async () => {
    const json: ApiResponse<HealthOverride[]> = await apiFetch(
      `/api/health/overrides?client_id=${encodeURIComponent(clientId)}`
    );
    if (!json.success) throw new Error(json.error ?? "Failed to load overrides");
    setOverrides(arrayOrEmpty<HealthOverride>(json.data));
  }, [clientId]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // Direct Supabase for the 3 reads below, not the /api/health
      // backend routes. OVERRIDES ARE NO LONGER ONE OF THEM: whether a
      // recorded override is in force is a rule (expiry in IST, an
      // unknown dimension, a later override superseding it) and the
      // calculation applies the same one, so it is served rather than
      // re-derived here — see loadOverrides.
      // routes — each is a plain firm-scoped filtered select (routers/
      // health.py's list_alerts/get_score_history do nothing
      // beyond that; get_client_health does one cheap, deterministic
      // reshape — reconstructing the `dimensions` object from the legacy
      // flat *_score columns when the JSONB column is empty — replicated
      // below rather than staying backend-routed for it). RLS
      // (health_scores/health_score_history/health_alerts/health_overrides
      // _assignment_scope, migration 084) enforces the same
      // can_access_client() assignment scoping the Python
      // assert_client_access()/filter_by_client() calls apply — verified
      // against the live DB. Dimension-detail (per-dimension dragging
      // factors) is genuine cross-table business logic and stays
      // backend-routed — see DimensionCard's handleExpand above.
      const supabase = getSupabaseClient();
      const [scoreRes, historyRes, alertsRes] = await Promise.all([
        supabase.from("health_scores").select("*").eq("client_id", clientId).limit(1).maybeSingle(),
        supabase
          .from("health_score_history")
          .select("id, overall_score, health_grade, recorded_at")
          .eq("client_id", clientId)
          .order("recorded_at", { ascending: false })
          .limit(20),
        // Paged (POST-A-135): unresolved alerts only ever accumulate until somebody resolves them.
        selectAll(() => supabase
          .from("health_alerts")
          .select("*")
          .eq("client_id", clientId)
          .eq("is_resolved", false)
          .order("created_at", { ascending: false })
          .order("id")),
      ]);
      if (scoreRes.error) throw scoreRes.error;
      if (!scoreRes.data) throw new Error("Health score not found — run /calculate first");
      const row = scoreRes.data as Record<string, unknown>;

      let dimensions = row.dimensions as Record<DimensionKey, DimensionValue> | null | undefined;
      if (!dimensions || Object.keys(dimensions).length === 0) {
        dimensions = {} as Record<DimensionKey, DimensionValue>;
        for (const k of DIMENSION_KEYS) {
          const legacy = Number(row[`${k}_score`] ?? 100);
          dimensions[k] = {
            score: legacy,
            weight: DIMENSION_WEIGHTS_BP[k],
            weighted: Math.floor((legacy * DIMENSION_WEIGHTS_BP[k]) / 10000),
          };
        }
      }

      setHealth({
        client_id: clientId,
        client_name: String(row.client_name ?? "—"),
        overall_score: Number(row.overall_score ?? 0),
        // The server's word where it is one of the five; a legacy letter or
        // nothing is read as the band of the score, never shown as a grade.
        grade: gradeOf(row.grade ?? row.health_grade, Number(row.overall_score ?? 0)),
        trend: String(row.trend ?? "+0"),
        dimensions,
        hard_override: (row.hard_override as string | null) ?? null,
        hard_override_reason: (row.hard_override_reason as string | null) ?? null,
        is_critical: Boolean(row.is_critical),
        is_at_risk: Boolean(row.is_at_risk),
        last_calculated_at: (row.last_calculated_at as string | null) ?? null,
      });

      if (historyRes.error) throw historyRes.error;
      setHistory((historyRes.data as HealthHistoryRecord[]) ?? []);

      if (alertsRes.error) throw alertsRes.error;
      setAlerts((alertsRes.data as HealthAlert[]) ?? []);

      await loadOverrides();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [clientId, loadOverrides]);

  useEffect(() => {
    // "" until the effect above resolves the id, "_placeholder" only if the
    // build-time shell URL is opened directly. Neither can load anything, so
    // clear the skeleton and fall through to the "Client not found" panel
    // below rather than leaving a skeleton up forever.
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    loadAll();
  }, [clientId, loadAll]);

  async function handleAddOverride() {
    if (!overrideForm.dimension || !overrideForm.reason.trim() || !overrideForm.override_score) return;
    if (overrideDates.first) { overrideDates.refuseWith(setOverrideSaveError); return; }
    setSavingOverride(true);
    setOverrideSaveError(null);
    let written = false;
    try {
      const json: ApiResponse<HealthOverride> = await apiFetch(
        `/api/health/scores/${clientId}/override`,
        {
          method: "POST",
          body: JSON.stringify({
            dimension: overrideForm.dimension,
            override_score: parseInt(overrideForm.override_score, 10),
            reason: overrideForm.reason.trim(),
            expires_at: overrideForm.expires_at || null,
          }),
        }
      );
      if (!json.success) throw new Error(json.error ?? "Failed to save override");
      // Re-read rather than unshifting `json.data`: the create response is the
      // stored row and carries no `in_force`, so pushing it in would show a
      // brand-new override with no sign of whether it is actually replacing
      // anything — the one question this screen could not answer before.
      // The override IS saved here. The dialog's hold ends with the WRITE and the dialog closes, and the re-read follows outside it:
      // a failed re-read told as a failed save would invite a second press, which posts a second override (found by the independent
      // review of the sweep that held this dialog).
      written = true;
      setOverrideModalOpen(false);
      setOverrideForm(EMPTY_OVERRIDE_FORM);
    } catch (e) {
      setOverrideSaveError(e instanceof Error ? e.message : "Failed to save");
    } finally {
      setSavingOverride(false);
    }
    if (written) {
      try { await loadOverrides(); }
      catch { setOverrideSaveError("The override was saved, but the list could not be read again. Reload the page to see it."); }
    }
  }

  async function handleRemoveOverride(overrideId: string) {
    // `DELETE /api/health/overrides/{id}` has existed, firm- and
    // assignment-guarded, since migration 059 and had no caller at all — so an
    // override recorded without an end date could never be withdrawn.
    setRemovingOverride(overrideId);
    setOverrideSaveError(null);
    try {
      const json: ApiResponse<unknown> = await apiFetch(
        `/api/health/overrides/${overrideId}`, { method: "DELETE" }
      );
      if (!json.success) throw new Error(json.error ?? "Failed to remove override");
      await loadOverrides();
    } catch (e) {
      setOverrideSaveError(e instanceof Error ? e.message : "Failed to remove");
    } finally {
      setRemovingOverride(null);
    }
  }

  if (loading) {
    return (
      <LoadingRegion label="Loading the client's health" className="p-4 sm:p-6 space-y-6">
        <Skeleton className="h-5 w-24" />
        <div className="rounded-xl border border-ps-border bg-white p-4 sm:p-6 shadow-sm">
          <div className="flex items-center gap-6">
            <div className="space-y-2 text-center">
              <Skeleton className="mx-auto h-12 w-16" />
              <Skeleton className="mx-auto h-2.5 w-8" />
            </div>
            <div className="h-16 w-px bg-ps-border" />
            <div className="space-y-2">
              <Skeleton className="h-2.5 w-16" />
              <Skeleton className="h-5 w-12 rounded-full" />
            </div>
            <div className="h-16 w-px bg-ps-border" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-4 w-40" />
              <Skeleton className="h-2.5 w-32" />
            </div>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 7 }).map((_, i) => (
            <div key={i} className="space-y-2 rounded-xl border border-ps-border bg-white p-3 shadow-sm">
              <div className="flex items-center justify-between">
                <Skeleton className="h-3 w-24" />
                <Skeleton className="h-3 w-6" />
              </div>
              <Skeleton className="h-2 w-full rounded-full" />
            </div>
          ))}
        </div>
      </LoadingRegion>
    );
  }

  if (error || !health) {
    return (
      <div className="p-4 sm:p-6">
        <Link href="/health" className="flex items-center gap-1 text-xs text-ps-hint hover:text-brand mb-4">
          <ChevronLeft size={14} /> Back
        </Link>
        <div className="bg-state-problem-surface text-state-problem rounded-lg px-5 py-4 text-sm border border-state-problem-border">
          {error ?? "Client not found"}
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 space-y-6">
      {/* Back nav */}
      <Link href="/health" className="flex items-center gap-1 text-xs text-ps-hint hover:text-brand">
        <ChevronLeft size={14} /> Health Monitor
      </Link>

      {/* Hard override banner */}
      {health.hard_override && (
        <div className="flex items-start gap-3 bg-state-problem-surface border border-state-problem-border rounded-lg px-5 py-3">
          <AlertTriangle size={16} className="text-state-problem mt-0.5 flex-shrink-0" />
          <div>
            <p className="text-sm font-semibold text-state-problem">Critical Override Active</p>
            <p className="text-xs text-state-problem mt-0.5">
              {health.hard_override_reason ?? "Hard override forcing Critical status regardless of score."}
            </p>
          </div>
        </div>
      )}

      {/* Hero — overall score */}
      <Card className="bg-white border border-ps-border">
        {/* On a phone the score and its band share the top row and the client's name runs underneath at full width: three columns
            squeezed the name into a strip a word wide and pushed the At Risk mark out of the card (POST-B-280). */}
        <CardContent className="p-4 sm:p-6 max-sm:p-4">
          <div className="flex items-center gap-6 max-sm:flex-wrap max-sm:gap-4">
            <div className="text-center">
              <p className={`text-6xl font-black ${scoreTextClass(health.overall_score)}`}>
                {health.overall_score}
              </p>
              <p className="text-xs text-ps-hint mt-1">/ 100</p>
              {health.trend && health.trend !== "+0" && (
                <p className={`text-xs font-medium mt-1 ${health.trend.startsWith("+") ? "text-state-ready" : "text-state-problem"}`}>
                  {health.trend} trend
                </p>
              )}
            </div>
            <div className="w-px h-16 bg-ps-border" />
            <div>
              <p className="text-xs text-ps-hint mb-1">Score Band</p>
              <Badge className={`text-sm px-3 py-1 font-semibold ${gradeBadgeClass(health.grade)}`}>
                {health.grade}
              </Badge>
            </div>
            <div className="w-px h-16 bg-ps-border max-sm:hidden" />
            <div className="max-sm:basis-full">
              <h2 className="text-lg font-semibold text-brand">{health.client_name}</h2>
              <p className="text-xs text-ps-hint mt-1">
                Last calculated: {formatDate(health.last_calculated_at)}
              </p>
              {health.is_critical && !health.hard_override && (
                <Badge className="mt-2 text-xs bg-state-problem-surface text-state-problem">Critical</Badge>
              )}
              {health.is_at_risk && !health.is_critical && (
                <Badge className="mt-2 text-xs bg-state-attention-surface text-state-attention">At Risk</Badge>
              )}
            </div>
          </div>
        </CardContent>
      </Card>

      {/* 7 dimension cards — Product Bible Chapter 16 */}
      <div>
        <div className="flex items-center justify-between mb-3 max-sm:flex-col max-sm:items-start max-sm:gap-1">
          <h3 className="text-sm font-semibold text-brand">Health Dimensions</h3>
          <p className="text-xs text-ps-hint">Click a dimension to see dragging factors</p>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {DIMENSION_KEYS.map((key) => {
            const value = health.dimensions?.[key] ?? { score: 100, weight: 0, weighted: 0 };
            return (
              <DimensionCard
                key={key}
                dimKey={key}
                value={value}
                clientId={clientId}
              />
            );
          })}
        </div>
      </div>

      {/* Score history */}
      <div>
        <h3 className="text-sm font-semibold text-brand mb-3">Score History</h3>
        <Card className="bg-white border border-ps-border">
          <CardContent className="p-0">
            {history.length === 0 ? (
              <div className="text-center py-10">
                <p className="text-sm text-ps-hint">No history records</p>
              </div>
            ) : (
              <div className="ps-table-scroll">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                      <th className="px-5 py-3 text-left font-medium">Calculated At</th>
                      <th className="px-3 py-3 text-left font-medium">Overall Score</th>
                      <th className="px-3 py-3 text-left font-medium">Band</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {history.slice(0, 10).map((record) => (
                      <tr key={record.id} className="hover:bg-ps-bg">
                        <td className="px-5 py-3 text-ps-hint text-xs">{formatDate(record.recorded_at)}</td>
                        <td className="px-3 py-3">
                          <span className={`font-bold ${scoreTextClass(record.overall_score)}`}>
                            {record.overall_score}
                          </span>
                          <span className="text-xs text-ps-hint">/100</span>
                        </td>
                        <td className="px-3 py-3">
                          {/* The engine's word for the score; a stored letter or nothing reads as the band of the score. */}
                          <Badge className={`text-2xs ${gradeBadgeClass(gradeOf(record.health_grade, record.overall_score))}`}>
                            {gradeOf(record.health_grade, record.overall_score)}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Active alerts */}
      <div>
        <h3 className="text-sm font-semibold text-brand mb-3">
          Active Alerts{" "}
          {alerts.length > 0 && (
            <span className="text-xs text-state-problem font-normal">({alerts.length})</span>
          )}
        </h3>
        <div className="space-y-2">
          {alerts.length === 0 ? (
            <p className="text-sm text-ps-hint py-4 text-center">No active alerts</p>
          ) : (
            alerts.map((alert) => (
              <Card key={alert.id} className="bg-white border border-ps-border">
                <CardContent className="p-4 flex items-start justify-between gap-4">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-1">
                      <Badge className={`text-3xs ${SEVERITY_COLORS[alert.severity]}`}>
                        {alert.severity.toUpperCase()}
                      </Badge>
                      {alert.dimension && (
                        <span className="text-3xs text-ps-hint">
                          {DIMENSION_META[alert.dimension as DimensionKey]?.label ?? alert.dimension}
                        </span>
                      )}
                    </div>
                    <p className="text-sm text-ps-ink">{alert.message}</p>
                    <p className="text-xs text-ps-hint mt-1">{formatDate(alert.created_at)}</p>
                  </div>
                </CardContent>
              </Card>
            ))
          )}
        </div>
      </div>

      {/* Active overrides */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-semibold text-brand">Overrides</h3>
          {mayScore && (
            <button
              onClick={() => {
                setOverrideForm(EMPTY_OVERRIDE_FORM);
                setOverrideSaveError(null);
                setOverrideModalOpen(true);
              }}
              className="flex items-center gap-1 text-xs text-brand border border-brand px-2.5 py-1 rounded hover:bg-brand-light/20"
            >
              <Plus size={12} /> Add Override
            </button>
          )}
        </div>
        <Card className="bg-white border border-ps-border">
          <CardContent className="p-0">
            {overrides.length === 0 ? (
              <div className="text-center py-10">
                <p className="text-sm text-ps-hint">No overrides recorded</p>
              </div>
            ) : (
              <div className="ps-table-scroll">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                      <th className="px-5 py-3 text-left font-medium">Dimension</th>
                      <th className="px-3 py-3 text-left font-medium">Score</th>
                      <th className="px-3 py-3 text-left font-medium">Reason</th>
                      <th className="px-3 py-3 text-left font-medium">Expires</th>
                      <th className="px-3 py-3 text-left font-medium">Created By</th>
                      <th className="px-3 py-3 text-right font-medium">&nbsp;</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {overrides.map((override) => {
                      // `in_force` is the SERVER's answer, never re-derived here
                      // — the calculation applies the same rule, and a screen
                      // that worked out its own idea of "expired" would be a
                      // second copy of it. An absent key reads as in force, so a
                      // browser deployed ahead of its backend renders as before.
                      const live = override.in_force !== false;
                      return (
                      <tr key={override.id} className={live ? "hover:bg-ps-hover" : "bg-ps-muted"}>
                        <td className="px-5 py-3">
                          <Badge className={live
                            ? "bg-state-ready-surface text-state-ready text-2xs"
                            : "bg-ps-muted text-ps-label text-2xs"}>
                            {DIMENSION_META[override.dimension as DimensionKey]?.label ?? override.dimension}
                          </Badge>
                          {!live && (
                            <p className="text-3xs text-ps-hint mt-1 max-w-xs">
                              {override.explanation ?? "Not in force."}
                            </p>
                          )}
                        </td>
                        <td className="px-3 py-3">
                          {live ? (
                            <span className="whitespace-nowrap">
                              {override.computed_score != null && (
                                <span className="text-ps-hint text-xs line-through mr-1.5">
                                  {override.computed_score}
                                </span>
                              )}
                              <span className={`font-bold ${scoreTextClass(override.override_score)}`}>
                                {override.override_score}
                              </span>
                            </span>
                          ) : (
                            <span className="font-bold text-ps-hint line-through">
                              {override.override_score}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-3 text-ps-body text-xs max-w-xs truncate">
                          {override.reason}
                        </td>
                        <td className="px-3 py-3 text-ps-hint text-xs">{formatDate(override.expires_at)}</td>
                        <td className="px-3 py-3 text-ps-hint text-xs">{override.created_by}</td>
                        <td className="px-3 py-3 text-right">
                          {mayScore && (
                            <Button variant="plain" size="none" spinner={false}
                              onClick={() => handleRemoveOverride(override.id)}
                              disabled={removingOverride === override.id}
                              className="text-xs text-state-problem hover:underline disabled:opacity-50"
                            >
                              {removingOverride === override.id ? "Removing…" : "Remove"}
                            </Button>
                          )}
                        </td>
                      </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            {/* What the dialog said while it was open is said here once it has closed: a removal's failure, and a re-read that failed after a save. */}
            {!overrideModalOpen && overrideSaveError && <div className="mt-3"><Callout tone="problem">{overrideSaveError}</Callout></div>}
          </CardContent>
        </Card>
      </div>

      {/* Add Override Modal */}
      {overrideModalOpen && (
        // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and its
        // Cancel are held while its own request is out.
        <Modal title="Add Score Override" maxWidthClass="max-w-md" onClose={() => { if (!savingOverride) setOverrideModalOpen(false); }}
          footer={<>
            <button
              onClick={() => setOverrideModalOpen(false)}
              disabled={savingOverride}
              className="flex-1 text-sm text-ps-label border border-ps-border py-2 rounded-md hover:bg-ps-bg disabled:opacity-50"
            >
              Cancel
            </button>
            <Button variant="plain" size="none" spinner={false}
              onClick={handleAddOverride}
              disabled={
                savingOverride ||
                !overrideForm.dimension ||
                !overrideForm.reason.trim() ||
                !overrideForm.override_score
              }
              className="flex-1 text-sm bg-gold text-brand-dark py-2 rounded-md hover:bg-gold-hover disabled:opacity-50"
            >
              {savingOverride ? "Saving…" : "Add Override"}
            </Button>
          </>}>
        <div className="space-y-3">
          <div>
            <label className="text-xs text-ps-label font-medium">Dimension *</label>
            <select aria-label="Dimension"
              value={overrideForm.dimension}
              onChange={(e) => setOverrideForm({ ...overrideForm, dimension: e.target.value as DimensionKey })}
              className="w-full mt-1 px-3 py-2 text-sm bg-white border border-ps-border-strong rounded-md text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
            >
              {OVERRIDE_DIMENSION_OPTIONS.map((key) => (
                <option key={key} value={key}>
                  {DIMENSION_META[key].label} ({DIMENSION_META[key].weightLabel})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-xs text-ps-label font-medium">Override Score (0–100) *</label>
            <input aria-label="Override Score (0–100)"
              type="number"
              min="0"
              max="100"
              value={overrideForm.override_score}
              onChange={(e) => setOverrideForm({ ...overrideForm, override_score: e.target.value })}
              className="w-full mt-1 px-3 py-2 text-sm bg-white border border-ps-border-strong rounded-md text-ps-ink placeholder:text-ps-hint focus:outline-none focus:ring-2 focus:ring-brand"
              placeholder="e.g. 75"
            />
          </div>
          <div>
            <label className="text-xs text-ps-label font-medium">Reason *</label>
            <textarea aria-label="Reason"
              rows={3}
              value={overrideForm.reason}
              onChange={(e) => setOverrideForm({ ...overrideForm, reason: e.target.value })}
              className="w-full mt-1 px-3 py-2 text-sm bg-white border border-ps-border-strong rounded-md text-ps-ink placeholder:text-ps-hint focus:outline-none focus:ring-2 focus:ring-brand resize-none"
              placeholder="Explain why this score is being overridden…"
            />
          </div>
          <div>
            <label className="text-xs text-ps-label font-medium">Expires At (optional)</label>
            <DateInput
              aria-label="Expires at (optional)"
              value={overrideForm.expires_at}
              onChange={(v) => setOverrideForm({ ...overrideForm, expires_at: v })}
              onStateChange={overrideDates.watch("expires", "Expires at")}
              className="w-full mt-1 px-3 py-2 text-sm bg-white border border-ps-border-strong rounded-md text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
            />
          </div>
        </div>
        {overrideSaveError && <Callout tone="problem">{overrideSaveError}</Callout>}
        </Modal>
      )}
    </div>
  );
}
