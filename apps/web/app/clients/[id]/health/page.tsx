"use client";

import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useState, useEffect, useCallback } from "react";
import { RefreshCw, Plus, Activity, AlertTriangle } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton, LoadingRegion } from "@/components/ui/skeleton";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { formatDate } from "@/lib/dates/format";
import { Callout } from "@/components/ui/callout";
import { arrayOrEmpty } from "@/lib/api/shape";
import { PageHeader } from "@/components/ui/page-header";
import { selectAll } from "@/lib/supabase/selectAll";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { doingOf, failureSentence, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import {
  HEALTH_DIMENSIONS, dimensionLabel, gradeBadgeClass, gradeOf, scoreBarClass, scoreTextClass, weightLabel,
  type HealthDimensionKey,
} from "@/lib/health/vocabulary";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";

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

// The row as `health_scores` stores it. The grade is a WORD from the engine's
// five bands (`domain/health/scoring.GRADE_BANDS`) — this used to be typed as
// a letter A–F that nothing has ever written, so every grade chip fell through
// to the grey default.
interface HealthScore {
  client_id: string;
  overall_score: number;
  grade?: string | null;
  health_grade?: string | null;
  /** Product Bible Chapter 16's seven, as the engine computed them. */
  dimensions?: Partial<Record<HealthDimensionKey, { score?: number }>> | null;
  last_calculated_at: string;
  is_critical: boolean;
  is_at_risk: boolean;
  // apex-overview-practice-04: this column was already coming back on every
  // `select("*")` above — the row just had nowhere in the type or the markup
  // to land, so a capped score (e.g. gstr3b_overdue_2months) rendered next to
  // an Overrides card reading "No overrides recorded", which is misleading:
  // the cap IS an override, just not one a CA recorded by hand. See
  // apps/web/app/health/[client_id]/HealthDetailClient.tsx, which already
  // renders this pair.
  hard_override?: string | null;
  hard_override_reason?: string | null;
  [column: string]: unknown;
}

interface HistoryRecord {
  id: string;
  overall_score: number;
  health_grade: string | null;
  recorded_at: string;
}

interface HealthAlert {
  id: string;
  alert_type: string;
  severity: "info" | "warning" | "critical";
  message: string;
  is_resolved: boolean;
  created_at: string;
}

interface HealthOverride {
  id: string;
  dimension?: string;
  override_score: number;
  // Answered by GET /api/health/overrides — see the firm health screen's
  // copy of this note. Whether an override is in force is the rule the
  // CALCULATION applies, so it is served rather than re-derived here.
  in_force?: boolean;
  not_in_force_because?: string | null;
  explanation?: string | null;
  computed_score?: number | null;
  reason: string;
  expires_at?: string;
  is_active: boolean;
  created_at: string;
}

interface ApiResponse<T> {
  success: boolean;
  data: T;
  error: string | null;
}

// ONE VOCABULARY FOR THE CARDS AND THE PICKER (sweep-client-misc-04).
//
// The cards used to read the LEGACY flat columns on `health_scores` —
// "Compliance, Accounting, Documents, Responsiveness, Relationship Risk,
// Financial Risk, Engagement Health" — while the Add Override picker below
// offered the model's own seven under different words. Three of the seven
// cards shared no word with any picker entry, and one of them was not a
// measurement at all: `relationship_risk_score` is written as a constant 100.
// So a CA wanting to override the "Financial Risk" card (which is Open Notices
// under another name) found no such entry to choose.
//
// Both now come from `lib/health/vocabulary.ts`, the same list the firm-level
// detail page and the Overview card render, pinned to the engine from the
// Python side. An override names a dimension the engine has, and the card it
// replaces carries the same name.
const DIMENSIONS = HEALTH_DIMENSIONS;

/** A dimension's score off the stored row: the engine's `dimensions` jsonb,
 *  or the per-dimension column the same calculation writes beside it. A
 *  dimension absent from both is shown as absent, never as a guessed 0. */
function dimensionScore(row: HealthScore, key: HealthDimensionKey): number | null {
  const fromJson = row.dimensions?.[key]?.score;
  if (typeof fromJson === "number") return fromJson;
  const fromColumn = row[`${key}_score`];
  return typeof fromColumn === "number" ? fromColumn : null;
}

const SEVERITY_COLORS: Record<string, string> = {
  info:     "bg-sev-low-surface text-sev-low",
  warning:  "bg-sev-medium-surface text-sev-medium",
  critical: "bg-sev-critical-surface text-sev-critical",
};

const EMPTY_OVERRIDE = { dimension: "compliance_health", override_score: "", reason: "", expires_at: "" };

export default function ClientHealthPage() {
  const mayScore = usePermissions().can("client", "write");
  const { clientId } = useClientNav();
  const [score, setScore] = useState<HealthScore | null>(null);
  const [history, setHistory] = useState<HistoryRecord[]>([]);
  const [alerts, setAlerts] = useState<HealthAlert[]>([]);
  const [overrides, setOverrides] = useState<HealthOverride[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [recalculating, setRecalculating] = useState(false);
  const [overrideModal, setOverrideModal] = useState(false);
  // An override with no expiry stays in force until somebody removes it, and a blank date is how "none" is sent: text that is not a date read
  // as blank, so an override meant to lapse on a date was recorded to last for ever (frontend_ux-19). The sentence is shown in the modal
  // once a save has been tried, and goes when the date is put right.
  const overrideDates = useDateProblems();
  const overrideRefusal = useDateRefusal(overrideDates.first);
  const [overrideForm, setOverrideForm] = useState(EMPTY_OVERRIDE);
  const [removingOverride, setRemovingOverride] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [savingOverride, setSavingOverride] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = recalculating || savingOverride;

  // Plain filtered reads — routed directly to Supabase (RLS: health_scores,
  // health_score_history, health_alerts all scope on
  // firm_id = get_my_firm_id(), migration 154). The FastAPI backend cold-starts
  // on its hosting tier, so reads that are just `.eq(...)` selects skip it
  // entirely, matching the pattern already used by Sales/Inventory/etc.
  // The actual score COMPUTATION (POST .../calculate) stays backend-routed —
  // that's real business logic, not a plain read.
  const loadOverrides = useCallback(async () => {
    // Not a plain read any more: which recorded overrides are actually in
    // force is a rule (expiry in IST, an unknown dimension, a later one
    // superseding it), and the score calculation applies the same one.
    const json: ApiResponse<HealthOverride[]> = await apiFetch(
      `/api/health/overrides?client_id=${encodeURIComponent(clientId)}`
    );
    if (!json.success) throw new Error(json.error ?? "Failed to load overrides");
    setOverrides(arrayOrEmpty<HealthOverride>(json.data));
  }, [clientId]);

  const loadAll = useCallback(async () => {
    if (!clientId) return;
    setLoading(true);
    setError(null);
    try {
      const supabase = getSupabaseClient();
      const [scoreRes, histRes, alertsRes] = await Promise.all([
        supabase.from("health_scores").select("*").eq("client_id", clientId).maybeSingle(),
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
      if (scoreRes.error) throw new Error(scoreRes.error.message);
      if (histRes.error) throw new Error(histRes.error.message);
      if (alertsRes.error) throw new Error(alertsRes.error.message);
      setScore((scoreRes.data as HealthScore | null) ?? null);
      setHistory((histRes.data as HistoryRecord[]) ?? []);
      setAlerts((alertsRes.data as HealthAlert[]) ?? []);
      await loadOverrides();
    } catch (e) {
      // the Supabase client hands back a plain object, not an Error: for a request that got no answer its `code` says so (lib/supabase/plainRestFetch) and failureSentence says it for what this screen was doing; every other message is left as it is
      setError(failureSentence(e, "Failed to load", "read"));
    } finally {
      setLoading(false);
    }
  }, [clientId, loadOverrides]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function handleRecalculate() {
    setRecalculating(true);
    try {
      const json: ApiResponse<HealthScore> & { detail?: string } = await apiFetch(
        `/api/health/scores/${clientId}/calculate`, { method: "POST" }
      );
      if (json.success) setScore(json.data);
      await loadAll();
      // A refusal is said, after the re-read (which clears the line): the server did not store a score built from data it could not
      // read, and a click that appears to do nothing is read as a score that is up to date.
      if (!json.success) setError(json.error ?? (typeof json.detail === "string" ? explainMfaRefusal(json.detail) : null) ?? "The score could not be calculated just now.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The score could not be calculated just now.");
    }
    finally { setRecalculating(false); }
  }

  async function handleAddOverride() {
    if (!overrideForm.reason.trim() || !overrideForm.override_score) return;
    if (overrideDates.first) { overrideRefusal.refuse(); return; }
    setSavingOverride(true);
    try {
      const json: ApiResponse<HealthOverride> = await apiFetch(
        `/api/health/scores/${clientId}/override`,
        {
          method: "POST",
          body: JSON.stringify({
            dimension: overrideForm.dimension || null,
            override_score: parseInt(overrideForm.override_score, 10),
            reason: overrideForm.reason.trim(),
            expires_at: overrideForm.expires_at || null,
          }),
        }
      );
      if (!json.success) throw new Error(json.error ?? "Failed");
      // Re-read rather than unshifting the create response: it is the stored
      // row and carries no `in_force`, so the CA would not learn whether the
      // override they just recorded is actually replacing anything.
      await loadOverrides();
      setOverrideModal(false);
      setOverrideForm(EMPTY_OVERRIDE);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save override");
    } finally {
      setSavingOverride(false);
    }
  }

  async function handleRemoveOverride(overrideId: string) {
    // `DELETE /api/health/overrides/{id}` has been written and guarded since
    // migration 059 with no caller, so an override with no end date could
    // never be withdrawn.
    setRemovingOverride(overrideId);
    setRemoveError(null);
    try {
      const json: ApiResponse<unknown> = await apiFetch(
        `/api/health/overrides/${overrideId}`, { method: "DELETE" }
      );
      if (!json.success) throw new Error(json.error ?? "Failed to remove override");
      await loadOverrides();
    } catch (e) {
      setRemoveError(e instanceof Error ? e.message : "Failed to remove override");
    } finally {
      setRemovingOverride(null);
    }
  }

  if (loading) {
    return (
      <LoadingRegion label="Loading the client's health" className="p-4 sm:p-6 space-y-6">
        {/* Score hero */}
        <div className="rounded-xl border border-ps-border bg-white p-4 sm:p-6 shadow-sm">
          <div className="flex items-center gap-6">
            <div className="text-center space-y-2">
              <Skeleton className="h-10 w-16 mx-auto" />
              <Skeleton className="h-2.5 w-8 mx-auto" />
            </div>
            <div className="w-px h-16 bg-ps-border" />
            <div className="space-y-2">
              <Skeleton className="h-2.5 w-12" />
              <Skeleton className="h-6 w-9 rounded" />
            </div>
            <div className="w-px h-16 bg-ps-border" />
            <div className="space-y-2">
              <Skeleton className="h-3 w-16" />
              <Skeleton className="h-2.5 w-24" />
            </div>
          </div>
        </div>

        {/* Dimension scores */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {[1, 2, 3, 4, 5, 6, 7].map((i) => (
            <div key={i} className="rounded-xl border border-ps-border bg-white p-4 space-y-3 shadow-sm">
              <div className="flex items-center justify-between">
                <Skeleton className="h-2.5 w-20" />
                <Skeleton className="h-3.5 w-6" />
              </div>
              <Skeleton className="h-2 w-full rounded-full" />
            </div>
          ))}
        </div>
      </LoadingRegion>
    );
  }

  if (!score) {
    return (
      <div className="p-4 sm:p-6 space-y-4">
        {error && <Callout tone="problem">{error}</Callout>}
        <Card className="bg-white border border-ps-border">
          <CardContent className="p-0">
            <EmptyState
              className="py-12"
              icon={<Activity size={32} />}
              title="No health score calculated yet"
              description="The score is recalculated every night. Calculate it now to see it straight away."
              action={
                <EmptyStateActions>
                  <EmptyStateAction
                    requires={["client", "write"]}
                    icon={<RefreshCw size={14} />}
                    label={recalculating ? "Calculating…" : "Calculate Now"}
                    onClick={() => handleRecalculate()}
                    disabled={actionInFlight}
                  />
                </EmptyStateActions>
              }
            />
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 space-y-6">
      <PageHeader
        title="Client Health"
        actions={mayScore && (
          <Button variant="plain" size="none" spinner={false}
            onClick={handleRecalculate}
            disabled={actionInFlight}
            className="flex items-center gap-1.5 text-xs text-ps-label border border-ps-border px-3 py-1.5 rounded hover:bg-ps-bg disabled:opacity-50"
          >
            <RefreshCw size={12} className={recalculating ? "animate-spin" : ""} />
            Recalculate
          </Button>
        )}
      />

      {error && <Callout tone="problem">{error}</Callout>}

      {/* Hard override banner — the automatic cap, not a recorded override.
          Ported from apps/web/app/health/[client_id]/HealthDetailClient.tsx
          so this client-scoped copy stops showing a capped score right next
          to "Overrides (0) — No overrides recorded" with nothing explaining
          why the number is what it is. */}
      {score.hard_override && (
        <div className="flex items-start gap-3 bg-state-problem-surface border border-state-problem-border rounded-lg px-5 py-3">
          <AlertTriangle size={16} className="text-state-problem mt-0.5 flex-shrink-0" />
          <div>
            <p className="text-sm font-semibold text-state-problem">Critical Override Active</p>
            <p className="text-xs text-state-problem mt-0.5">
              {score.hard_override_reason ?? "Hard override forcing Critical status regardless of score."}
            </p>
          </div>
        </div>
      )}

      {/* Score hero */}
      <Card className="bg-white border border-ps-border">
        <CardContent className="p-4 sm:p-6">
          <div className="flex items-center gap-6">
            <div className="text-center">
              <p className={`text-6xl font-black ${scoreTextClass(score.overall_score)}`}>{score.overall_score}</p>
              <p className="text-xs text-ps-hint mt-1">/ 100</p>
            </div>
            <div className="w-px h-16 bg-ps-border" />
            <div>
              <p className="text-xs text-ps-hint mb-1">Grade</p>
              {(() => {
                const g = gradeOf(score.grade ?? score.health_grade, score.overall_score);
                return <Badge className={`text-lg px-3 py-1 ${gradeBadgeClass(g)}`}>{g}</Badge>;
              })()}
            </div>
            <div className="w-px h-16 bg-ps-border" />
            <div className="space-y-1">
              {score.is_critical && <Badge className="bg-state-problem-surface text-state-problem text-3xs">CRITICAL</Badge>}
              {score.is_at_risk && !score.is_critical && <Badge className="bg-state-attention-surface text-state-attention text-3xs">AT RISK</Badge>}
              <p className="text-2xs text-ps-hint">Last: {formatDate(score.last_calculated_at)}</p>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Dimensions */}
      <div>
        <h2 className="text-sm font-semibold text-brand mb-3">Dimension Scores</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {DIMENSIONS.map((d) => {
            const val = dimensionScore(score, d.key);
            return (
              <Card key={d.key} className="bg-white border border-ps-border">
                <CardContent className="p-4">
                  <div className="flex items-center justify-between mb-2">
                    <p className="text-xs text-ps-hint" title={d.description}>
                      {d.label} <span className="text-ps-hint">· {weightLabel(d.weightBp)}</span>
                    </p>
                    {val === null
                      ? <span className="text-sm text-ps-hint">—</span>
                      : <span className={`text-sm font-bold ${scoreTextClass(val)}`}>{val}</span>}
                  </div>
                  <div className="h-2 bg-ps-border rounded-full overflow-hidden">
                    {val !== null && (
                      <div className={`h-full rounded-full ${scoreBarClass(val)}`} style={{ width: `${val}%` }} />
                    )}
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      </div>

      {/* Active alerts */}
      {alerts.length > 0 && (
        <div>
          <h2 className="text-sm font-semibold text-brand mb-3">Active Alerts ({alerts.length})</h2>
          <div className="space-y-2">
            {alerts.map((a) => (
              <Card key={a.id} className="bg-white border border-ps-border">
                <CardContent className="p-4">
                  <div className="flex items-center gap-2 mb-1">
                    <Badge className={`text-3xs ${SEVERITY_COLORS[a.severity] ?? "bg-ps-muted text-ps-label"}`}>
                      {a.severity.toUpperCase()}
                    </Badge>
                    <span className="text-3xs text-ps-hint">{a.alert_type}</span>
                  </div>
                  <p className="text-sm text-ps-ink">{a.message}</p>
                  <p className="text-xs text-ps-hint mt-1">{formatDate(a.created_at)}</p>
                </CardContent>
              </Card>
            ))}
          </div>
        </div>
      )}

      {/* Score history */}
      {history.length > 0 && (
        <div>
          <h2 className="text-sm font-semibold text-brand mb-3">Score History</h2>
          <Card className="bg-white border border-ps-border">
            <CardContent className="p-0">
              <div className="ps-table-scroll">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                      <th className="px-5 py-3 text-left font-medium">Calculated At</th>
                      <th className="px-3 py-3 text-left font-medium">Score</th>
                      <th className="px-3 py-3 text-left font-medium">Grade</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {history.slice(0, 10).map((h) => (
                      <tr key={h.id} className="hover:bg-ps-bg">
                        <td className="px-5 py-3 text-ps-hint text-xs">{formatDate(h.recorded_at)}</td>
                        <td className="px-3 py-3">
                          <span className={`font-bold ${scoreTextClass(h.overall_score)}`}>{h.overall_score}</span>
                          <span className="text-xs text-ps-hint">/100</span>
                        </td>
                        <td className="px-3 py-3">
                          {(() => {
                            const g = gradeOf(h.health_grade, h.overall_score);
                            return <Badge className={`text-2xs ${gradeBadgeClass(g)}`}>{g}</Badge>;
                          })()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {/* Overrides */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-semibold text-brand">Overrides ({overrides.length})</h2>
          {mayScore && (
            <button
              onClick={() => { setOverrideForm(EMPTY_OVERRIDE); overrideRefusal.clear(); setOverrideModal(true); }}
              className="flex items-center gap-1 text-xs text-brand border border-brand px-2.5 py-1 rounded hover:bg-brand-light/20"
            >
              <Plus size={12} /> Add Override
            </button>
          )}
        </div>
        {removeError && <div className="mb-2"><Callout tone="problem">{removeError}</Callout></div>}
        <Card className="bg-white border border-ps-border">
          <CardContent className="p-0">
            {overrides.length === 0 ? (
              <div className="py-8 text-center">
                <p className="text-sm text-ps-hint">
                  {score.hard_override
                    ? "No overrides recorded by hand — an automatic override is currently in force (see above)."
                    : "No overrides recorded"}
                </p>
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
                      <th className="px-3 py-3 text-right font-medium">&nbsp;</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {overrides.map((o) => {
                      // The SERVER's answer. An absent key reads as in force, so
                      // a browser deployed ahead of its backend renders exactly
                      // as it did before.
                      const live = o.in_force !== false;
                      return (
                      <tr key={o.id} className={live ? "hover:bg-ps-hover" : "bg-ps-muted"}>
                        <td className="px-5 py-3">
                          <Badge className={live
                            ? "bg-state-ready-surface text-state-ready text-3xs"
                            : "bg-ps-muted text-ps-label text-3xs"}>
                            {dimensionLabel(o.dimension)}
                          </Badge>
                          {!live && (
                            <p className="text-3xs text-ps-hint mt-1 max-w-xs">
                              {o.explanation ?? "Not in force."}
                            </p>
                          )}
                        </td>
                        <td className="px-3 py-3 font-bold text-xs">
                          {live ? (
                            <span className="whitespace-nowrap">
                              {o.computed_score != null && (
                                <span className="text-ps-hint line-through mr-1.5 font-normal">
                                  {o.computed_score}
                                </span>
                              )}
                              <span className={scoreTextClass(o.override_score)}>{o.override_score}</span>
                            </span>
                          ) : (
                            <span className="text-ps-hint line-through">{o.override_score}</span>
                          )}
                        </td>
                        <td className="px-3 py-3 text-ps-body text-xs max-w-xs truncate">{o.reason}</td>
                        <td className="px-3 py-3 text-ps-hint text-xs">{formatDate(o.expires_at)}</td>
                        <td className="px-3 py-3 text-right">
                          {mayScore && (
                            <Button variant="plain" size="none" spinner={false}
                              onClick={() => handleRemoveOverride(o.id)}
                              disabled={removingOverride === o.id}
                              className="text-xs text-state-problem hover:underline disabled:opacity-50"
                            >
                              {removingOverride === o.id ? "Removing…" : "Remove"}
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
          </CardContent>
        </Card>
      </div>

      {/* Override Modal */}
      {overrideModal && (
        // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and its
        // Cancel are held while its own request is out.
        <Modal title="Add Override" maxWidthClass="max-w-md" onClose={() => { if (!actionInFlight) setOverrideModal(false); }}
          footer={<>
            <button disabled={actionInFlight} onClick={() => setOverrideModal(false)} className="flex-1 text-sm text-ps-label border border-ps-border py-2 rounded-md hover:bg-ps-bg disabled:opacity-50">Cancel</button>
            <Button variant="plain" size="none" spinner={false}
              onClick={handleAddOverride}
              disabled={actionInFlight || !overrideForm.reason.trim() || !overrideForm.override_score}
              className="flex-1 text-sm bg-gold text-brand-dark py-2 rounded-md hover:bg-gold-hover disabled:opacity-50"
            >
              {savingOverride ? "Saving…" : "Add Override"}
            </Button>
          </>}>
        <div className="space-y-3">
          <div>
            <label className="text-xs text-ps-label">Dimension</label>
            <select aria-label="Dimension"
              value={overrideForm.dimension}
              onChange={(e) => setOverrideForm({ ...overrideForm, dimension: e.target.value })}
              className="w-full mt-1 px-3 py-2 text-sm bg-white border border-ps-border-strong rounded-md text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
            >
              {DIMENSIONS.map((d) => (
                <option key={d.key} value={d.key}>{d.label} ({weightLabel(d.weightBp)})</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-xs text-ps-label">Override Score (0–100) *</label>
            <input aria-label="Override Score (0–100)"
              type="number" min="0" max="100"
              value={overrideForm.override_score}
              onChange={(e) => setOverrideForm({ ...overrideForm, override_score: e.target.value })}
              className="w-full mt-1 px-3 py-2 text-sm bg-white border border-ps-border-strong rounded-md text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
              placeholder="0–100"
            />
          </div>
          <div>
            <label className="text-xs text-ps-label">Reason *</label>
            <textarea aria-label="Reason"
              rows={3}
              value={overrideForm.reason}
              onChange={(e) => setOverrideForm({ ...overrideForm, reason: e.target.value })}
              className="w-full mt-1 px-3 py-2 text-sm bg-white border border-ps-border-strong rounded-md text-ps-ink resize-none focus:outline-none focus:ring-2 focus:ring-brand"
              placeholder="Explain why…"
            />
          </div>
          <div>
            <label className="text-xs text-ps-label">Expires At (optional)</label>
            <DateInput
              aria-label="Expires at (optional)"
              value={overrideForm.expires_at}
              onChange={(v) => setOverrideForm({ ...overrideForm, expires_at: v })}
              onStateChange={overrideDates.watch("expires", "Expires at")}
              className="w-full mt-1 px-3 py-2 text-sm bg-white border border-ps-border-strong rounded-md text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
            />
          </div>
        </div>
        {overrideRefusal.shown && (
          <p role="alert" className="mt-3 text-xs text-state-problem">{overrideRefusal.shown}</p>
        )}
        </Modal>
      )}
    </div>
  );
}
