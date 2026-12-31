"use client";

import { Button } from "@/components/ui/button";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ClientAiChat } from "@/components/ai/ClientAiChat";
import { Sparkles, AlertTriangle, RefreshCw } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { SkeletonText, LoadingRegion } from "@/components/ui/skeleton";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { usePermissions } from "@/lib/auth/AuthContext";
import { api } from "@/lib/api";

interface AiInsight {
  id: string;
  insight_type: string;
  title: string;
  description: string;
  severity: "critical" | "high" | "medium" | "low" | "info";
  status: "open" | "acknowledged" | "resolved" | "dismissed";
  created_at: string;
}

/**
 * The client's AI section (POST-A-677): "Ask the AI" is the AI inside this client's workspace, reading this client's data
 * only, with its chats kept on the server; "Insights" is the rule-based list that was here before, and stays rule-based and
 * said so. Which is open is in the address (`?view=insights`), the route itself being unchanged (decision D10).
 */
export default function ClientAiPage() {
  const { clientId } = useClientNav();
  const params = useSearchParams();
  const view = params.get("view") === "insights" ? "insights" : "ask";
  // A question handed over from the general AI (its "Ask in … AI" button, 12-12-2026, IST): typed into the box, never sent.
  const handedOver = params.get("q") ?? undefined;
  const tab = (on: boolean) =>
    `-mb-px border-b-2 px-3 py-2 text-sm font-medium ${on ? "border-brand text-brand" : "border-transparent text-ps-label hover:text-ps-ink"}`;
  return (
    <div className="p-4 sm:p-6 max-w-6xl mx-auto space-y-4">
      <nav aria-label="AI and insights" className="flex gap-1 border-b border-ps-border">
        <Link href="?" replace scroll={false} aria-current={view === "ask" ? "page" : undefined} className={tab(view === "ask")}>Ask the AI</Link>
        <Link href="?view=insights" replace scroll={false} aria-current={view === "insights" ? "page" : undefined} className={tab(view === "insights")}>Insights (rule-based)</Link>
      </nav>
      {view === "ask" ? <ClientAiChat key={handedOver ?? ""} clientId={clientId} initialQuestion={handedOver} /> : <RuleBasedInsights />}
    </div>
  );
}

function RuleBasedInsights() {
  const { clientId } = useClientNav();
  const [insights, setInsights] = useState<AiInsight[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no insights generated yet" — a masked
  // failure here reads as a client with nothing to flag, which it may not be.
  const [loadFailed, setLoadFailed] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [generateError, setGenerateError] = useState<string | null>(null);
  // `rbac("report", "write")` is what the endpoint asks for. `resolved` keeps
  // the button out of the way while the permission map is still in flight,
  // rather than flashing a control the server would refuse.
  const { can, resolved } = usePermissions();
  const mayGenerate = resolved && can("report", "write");

  /**
   * ⚠️ THE GENERATOR EXISTED AND NOTHING COULD PRESS IT.
   * `services/ai_insight_service.generate_insights_for_client` is written and
   * tested, `POST /api/ai-insights/generate/{client_id}` mounts it, and
   * `api.aiInsights.generate` has carried the method in `lib/api` with NO
   * caller — so this screen read `ai_insights` over PostgREST and showed an
   * empty list for every client, for ever, with a working writer one button
   * away. The `capital_wip` shape again.
   *
   * ⚠️ AND THE EMPTY STATE SAID SOMETHING FALSE: "Insights are generated
   * automatically as activity is recorded for this client." Nothing generates
   * them automatically — no job, no trigger, no posting path — so that
   * sentence told a CA to wait for something that was never going to happen,
   * which is worse than an empty screen that admits it.
   */
  async function generate() {
    if (!clientId || clientId === "_placeholder") return;
    setGenerating(true);
    setGenerateError(null);
    try {
      const res = await api.aiInsights.generate(clientId) as
        { success?: boolean; error?: string };
      // An answer that did not succeed is never shown as "done".
      if (!res?.success) {
        setGenerateError(res?.error || "The insights could not be generated.");
        return;
      }
      await load();
    } catch (e) {
      setGenerateError(e instanceof Error ? e.message : "The insights could not be generated.");
    } finally {
      setGenerating(false);
    }
  }

  // Put away: what somebody dismissed. An open one, or one marked as seen, stays on the list (POST-A-162).
  const [showDismissed, setShowDismissed] = useState(false);
  const [settling, setSettling] = useState<string | null>(null);
  const [settleError, setSettleError] = useState<string | null>(null);

  /** Marks one as seen, or puts it away. The generator raises a dismissed one again only if it is still true when somebody presses Generate. */
  async function settle(insight: AiInsight, how: "acknowledge" | "dismiss") {
    if (settling) return;
    setSettling(insight.id);
    setSettleError(null);
    try {
      const res = await (how === "acknowledge" ? api.aiInsights.acknowledge(insight.id) : api.aiInsights.dismiss(insight.id)) as { success?: boolean; error?: string };
      if (!res?.success) { setSettleError(res?.error || "That was not saved."); return; }
      await load(showDismissed);
    } catch (e) {
      setSettleError(e instanceof Error ? e.message : "That was not saved.");
    } finally {
      setSettling(null);
    }
  }

  async function load(put = showDismissed) {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true);
    try {
      const { getSupabaseClient } = await import("@/lib/supabase/client");
      const supabase = getSupabaseClient();
      const { data, error } = await supabase
        .from("ai_insights")
        // insight_type, not "type" — PostgREST rejects the WHOLE select on one
        // unknown column, so this query used to 400 and the page rendered its
        // error state instead of any insights at all.
        .select("id, insight_type, title, description, severity, status, created_at")
        .eq("client_id", clientId)
        .in("status", put ? ["dismissed"] : ["open", "acknowledged"])
        .order("created_at", { ascending: false })
        .limit(20);
      if (error) throw error;
      setInsights(data ?? []);
      setLoadFailed(false);
    } catch {
      setInsights([]);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { load(showDismissed); }, [clientId, showDismissed]); // eslint-disable-line react-hooks/exhaustive-deps

  const SEVERITY_COLORS = {
    info: "bg-sev-low-surface border-sev-low-border text-sev-low",
    low: "bg-sev-low-surface border-sev-low-border text-sev-low",
    medium: "bg-sev-medium-surface border-sev-medium-border text-sev-medium",
    high: "bg-sev-high-surface border-sev-high-border text-sev-high",
    critical: "bg-sev-critical-surface border-sev-critical-border text-sev-critical",
  };

  return (
    <div className="max-w-4xl mx-auto space-y-4">
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-3">
            <CardTitle className="text-sm flex items-center gap-2">
              <Sparkles size={15} className="text-gold" />
              Insights
              {/* RULE-BASED, and said so (ai-10): every row is a sentence the
                  application assembled from a record — an overdue filing, a
                  deadline inside a week, a low health score — and no AI model
                  reads or writes any of it. The AI label belongs to the screens
                  where one does. */}
              <span className="text-3xs font-medium text-ps-hint border border-ps-border rounded-full px-2 py-0.5">
                rule-based
              </span>
            </CardTitle>
            {mayGenerate && (
              <Button variant="plain" size="none" spinner={false}
                onClick={generate}
                disabled={generating || loading}
                className="shrink-0 flex items-center gap-1.5 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label disabled:opacity-50"
              >
                {generating
                  ? <RefreshCw size={12} className="animate-spin" />
                  : <Sparkles size={12} />}
                {generating ? "Generating…" : "Generate"}
              </Button>
            )}
          </div>
          {generateError && (
            <p className="text-xs text-state-problem mt-2">{generateError}</p>
          )}
          {settleError && <p role="alert" className="text-xs text-state-problem mt-2">{settleError}</p>}
          <label className="mt-2 flex items-center gap-2 text-xs text-ps-label">
            <input type="checkbox" checked={showDismissed} onChange={(e) => setShowDismissed(e.target.checked)} />
            Show what was dismissed
          </label>
        </CardHeader>
        <CardContent>
          {loading ? (
            <LoadingRegion label="Loading insights" className="space-y-3">
              {[1, 2, 3].map((i) => (
                <div key={i} className="rounded-lg border border-ps-border px-4 py-3">
                  <SkeletonText lines={2} />
                </div>
              ))}
            </LoadingRegion>
          ) : loadFailed ? (
            <div className="text-center py-12 space-y-2">
              <p className="text-sm text-state-problem font-medium">Couldn&apos;t load insights — the request failed or timed out.</p>
              <button disabled={loading} onClick={() => load()} className="disabled:opacity-40 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
            </div>
          ) : insights.length === 0 ? (
            <div className="text-center py-12 space-y-2">
              <Sparkles className="w-8 h-8 text-ps-disabled mx-auto" />
              <p className="text-sm text-ps-hint">{showDismissed ? "Nothing has been dismissed" : "No insights yet"}</p>
              <p className="text-xs text-ps-hint max-w-sm mx-auto">
                {showDismissed ? "An insight you dismiss is kept here." : mayGenerate
                  ? "Nothing generates these on its own — press Generate to read this client's books, compliance and activity and record what it finds."
                  : "Nothing generates these on its own. Someone with report-write permission can generate them from this screen."}
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {insights.map((insight) => (
                <div
                  key={insight.id}
                  className={`rounded-lg border px-4 py-3 ${SEVERITY_COLORS[insight.severity] ?? SEVERITY_COLORS.info}`}
                >
                  <div className="flex items-start gap-2">
                    {insight.severity !== "info" && <AlertTriangle size={14} className="mt-0.5 shrink-0" />}
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium">{insight.title}</p>
                      {insight.description && (
                        <p className="text-xs mt-0.5">{insight.description}</p>
                      )}
                      {insight.status === "acknowledged" && <p className="text-3xs mt-1 text-ps-label">Marked as seen</p>}
                    </div>
                    {mayGenerate && insight.status !== "dismissed" && (
                      <div className="flex shrink-0 gap-2 text-xs">
                        {insight.status === "open" && (
                          <Button variant="plain" size="none" disabled={settling !== null} onClick={() => settle(insight, "acknowledge")} className="underline disabled:opacity-50">Mark as seen</Button>
                        )}
                        <Button variant="plain" size="none" disabled={settling !== null} onClick={() => settle(insight, "dismiss")} className="underline disabled:opacity-50">Dismiss</Button>
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
