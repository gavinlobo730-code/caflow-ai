"use client";

import { Button } from "@/components/ui/button";
import { useState, useEffect } from "react";
import { Bell, CheckCircle } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { TransactionListSkeleton } from "@/components/ui/skeleton";
import { getSupabaseClient } from "@/lib/supabase/client";
import { formatDate } from "@/lib/dates/format";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { selectAll } from "@/lib/supabase/selectAll";
import { doingOf, failureSentence, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import type { Body } from "@/lib/api/contract";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch(path: string, opts?: RequestInit) {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token ?? "";
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, { ...opts, headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(opts?.headers ?? {}) } }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}
// apiFetch stays — the resolve action below is a real write (audit,
// resolved_by) and remains backend-routed.

// Matches the health_alerts.severity CHECK constraint (migration 059) — not
// the low/medium/high/critical vocabulary this used to declare, which never
// existed in the DB and left "info"/"warning" alerts always falling back to
// the default gray badge.
interface HealthAlert {
  id: string; alert_type: string; severity: "info" | "warning" | "critical";
  message: string; client_id: string; is_resolved: boolean; created_at: string;
}

const SEVERITY_COLORS: Record<string, string> = {
  info: "bg-sev-low-surface text-sev-low",
  warning: "bg-sev-medium-surface text-sev-medium",
  critical: "bg-sev-critical-surface text-sev-critical",
};

export default function HealthAlertsPage() {
  const [alerts, setAlerts] = useState<HealthAlert[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [resolving, setResolving] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        // Direct Supabase, not /api/health/alerts — plain firm-scoped
        // filtered select (routers/health.py:list_alerts, no client_id/
        // severity params here). RLS (health_alerts_assignment_scope,
        // migration 084) enforces the same can_access_client() assignment
        // scoping list_alerts applies in Python via filter_by_client() —
        // verified against the live DB.
        const supabase = getSupabaseClient();
        const { data, error: sbError } = await selectAll(() => supabase
          .from("health_alerts")
          .select("*")
          .eq("is_resolved", false)
          .order("created_at", { ascending: false })
          .order("id"));
        if (sbError) throw sbError;
        setAlerts((data as HealthAlert[]) ?? []);
      } catch (e) { setError(e instanceof Error ? e.message : "Failed"); }
      finally { setLoading(false); }
    })();
  }, []);

  async function handleResolve(alertId: string) {
    setResolving(alertId);
    try {
      const json = await apiFetch(`/api/health/alerts/${alertId}/resolve`, { method: "POST", body: JSON.stringify({} satisfies Body<"POST /api/health/alerts/{alert_id}/resolve">) });
      if (json.success) setAlerts((prev) => prev.filter((a) => a.id !== alertId));
    } catch (e) {
      // Said, not swallowed: a resolve that did not answer may have landed, and the alert would sit on the list as if nothing had been asked.
      setError(failureSentence(e, "Couldn't resolve the alert.", "write"));
    }
    finally { setResolving(null); }
  }

  return (
    <div className="p-4 sm:p-6 space-y-5 bg-ps-bg min-h-full">
      <PageHeader
        icon={<Bell size={20} className="text-state-attention" />}
        title="Health Alerts"
        subtitle="Active unresolved alerts across the clients you can see"
      />
      {error && <Callout tone="problem">{error}</Callout>}
      {loading ? (
        <TransactionListSkeleton rows={3} />
      ) : alerts.length === 0 ? (
        <Card className="bg-white border-ps-border shadow-sm"><CardContent className="py-12 text-center"><CheckCircle size={32} className="text-state-ready mx-auto mb-2" /><p className="text-sm text-ps-hint">No active alerts — all clear</p></CardContent></Card>
      ) : (
        <div className="space-y-2">
          {alerts.map((a) => (
            <Card key={a.id} className="bg-white border-ps-border shadow-sm">
              <CardContent className="p-4 flex items-start justify-between gap-4">
                <div className="flex-1">
                  <div className="flex items-center gap-2 mb-1">
                    <Badge className={`text-3xs ${SEVERITY_COLORS[a.severity] ?? "bg-ps-muted text-ps-label"}`}>{a.severity.toUpperCase()}</Badge>
                    <span className="text-3xs text-ps-hint">{a.alert_type}</span>
                  </div>
                  <p className="text-sm text-ps-ink">{a.message}</p>
                  <p className="text-xs text-ps-hint mt-1">Client: {a.client_id.slice(0,12)}… · {formatDate(a.created_at)}</p>
                </div>
                <Button variant="plain" size="none" spinner={false}
                  onClick={() => handleResolve(a.id)}
                  disabled={resolving === a.id}
                  className="shrink-0 text-xs text-brand border border-brand-light px-2.5 py-1 rounded hover:bg-brand-surface disabled:opacity-50"
                >
                  {resolving === a.id ? "…" : "Resolve"}
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
