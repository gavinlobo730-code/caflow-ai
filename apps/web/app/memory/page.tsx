"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/dates/format";
import { PageHeader } from "@/components/ui/page-header";
import {
  Brain,
  AlertTriangle,
  CheckCircle2,
  XCircle,
  RefreshCw,
  User,
  TrendingUp,
  TrendingDown,
  ShieldAlert,
  Loader2,
  ChevronRight,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { ListWindowNotice } from "@/components/lists/ListWindowNotice";
import { readWindow } from "@/lib/lists/readWindow";
import { windowDescription } from "@/lib/lists/window";
import { SectionPlaceholder } from "@/components/ui/page-frame";

// ── Interfaces ────────────────────────────────────────────────────────────────

interface MemoryTrigger {
  id: string;
  client_id?: string;
  trigger_type: string;
  title: string;
  what_detected: string;
  evidence: string[];
  why_it_matters: string;
  recommended_action: string;
  confidence: number;
  severity: string;
  status: string;
  created_at: string;
}

interface ClientProfile {
  id: string;
  client_id: string;
  client_name: string | null;
  /** Null where nothing was there to measure, as the three beside it (POST-A-998). */
  compliance_score: number | null;
  avg_response_time_days?: number | null;
  /** The share of this client's tasks that is finished, whatever the column is called. */
  portal_engagement: number | null;
  /** The share of this client's tasks that is not late. */
  doc_upload_reliability: number | null;
  recurring_issues: Array<{ type: string; count: number }>;
  missed_deadline_count: number;
  // `cash_flow_risk_months` is deliberately absent. The column survives
  // (migrations 070/320) and the payload still carries an empty list, but
  // nothing writes it: it used to be the two months in which the PRACTICE
  // had created the most tasks, wearing a name about the client's money.
  // Declaring it here would invite the next person to render it.
  last_computed_at: string;
}

interface PatternAnomaly {
  id: string;
  client_id?: string;
  anomaly_type: string;
  metric_name: string;
  baseline_value: number;
  actual_value: number;
  deviation_pct: number;
  deviation_score: number;
  period: string;
  explanation: string;
  evidence: string[];
  status: string;
  created_at: string;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

const SEVERITY_STYLES: Record<string, string> = {
  critical: "bg-sev-critical-surface text-sev-critical border border-sev-critical-border",
  high: "bg-sev-high-surface text-sev-high border border-sev-high-border",
  medium: "bg-sev-medium-surface text-sev-medium border border-sev-medium-border",
  low: "bg-sev-low-surface text-sev-low border border-sev-low-border",
};

const TRIGGER_TYPE_LABELS: Record<string, string> = {
  repeat_issue: "Repeat Issue",
  deadline_at_risk: "Deadline Risk",
  cash_flow_warning: "Cash Flow",
  year_end_readiness: "Year End",
  pattern_anomaly: "Anomaly",
};

function SeverityBadge({ severity }: { severity: string }) {
  return (
    <span className={`text-2xs font-semibold px-2 py-0.5 rounded-full ${SEVERITY_STYLES[severity] ?? "bg-ps-muted text-ps-label"}`}>
      {severity.toUpperCase()}
    </span>
  );
}

function ConfidenceBar({ value }: { value: number }) {
  const color = value >= 80 ? "bg-sev-ok" : value >= 60 ? "bg-sev-medium" : "bg-sev-critical";
  return (
    <div className="flex items-center gap-2">
      <div className="w-20 h-1.5 rounded-full bg-ps-border overflow-hidden">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${value}%` }} />
      </div>
      <span className="text-2xs text-ps-hint">{value}%</span>
    </div>
  );
}

// ── Tab: Triggers ─────────────────────────────────────────────────────────────

function TriggersTab() {
  const [triggers, setTriggers] = useState<MemoryTrigger[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [acting, setActing] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      const res = await api.memory.listTriggers({ status: "active" }) as { data: { triggers: MemoryTrigger[] } };
      setTriggers(res.data?.triggers ?? []);
      setLoadError(null);
    } catch (e) {
      setTriggers([]);
      setLoadError(e instanceof Error ? e.message : "Couldn't load memory triggers.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const acknowledge = async (id: string) => {
    setActing(id);
    try {
      await api.memory.acknowledgeTrigger(id);
      setTriggers((prev) => prev.filter((t) => t.id !== id));
    } finally {
      setActing(null);
    }
  };

  const dismiss = async (id: string) => {
    setActing(id);
    try {
      await api.memory.dismissTrigger(id);
      setTriggers((prev) => prev.filter((t) => t.id !== id));
    } finally {
      setActing(null);
    }
  };

  if (loading) return (
    <SectionPlaceholder label="Loading triggers" shape="list" rows={5} />
  );

  if (loadError) return (
    <div className="flex flex-col items-center justify-center py-20 text-ps-hint gap-3">
      <AlertTriangle size={40} className="text-state-problem" />
      <p className="font-medium text-state-problem">{loadError}</p>
      <button onClick={load} disabled={loading} className="text-sm px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label disabled:opacity-40">Retry</button>
    </div>
  );

  if (triggers.length === 0) return (
    <div className="flex flex-col items-center justify-center py-20 text-ps-hint gap-3">
      <CheckCircle2 size={40} className="text-state-ready" />
      <p className="font-medium text-ps-hint">No active memory triggers</p>
      <p className="text-sm">All patterns look healthy for your portfolio.</p>
    </div>
  );

  return (
    <div className="space-y-3">
      {triggers.map((t) => (
        <div key={t.id} className="bg-white rounded-xl border border-ps-border p-5 shadow-sm hover:shadow-md transition-shadow">
          <div className="flex items-start justify-between gap-3">
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2 flex-wrap mb-1">
                <span className="text-2xs font-medium px-2 py-0.5 rounded-full bg-brand-light/30 text-brand">
                  {TRIGGER_TYPE_LABELS[t.trigger_type] ?? t.trigger_type}
                </span>
                <SeverityBadge severity={t.severity} />
                <ConfidenceBar value={t.confidence} />
              </div>
              <h3 className="font-semibold text-ps-ink text-sm">{t.title}</h3>
              <p className="text-sm text-ps-hint mt-0.5">{t.what_detected}</p>
            </div>
          </div>

          {t.evidence.length > 0 && (
            <div className="mt-3 bg-ps-bg rounded-lg p-3">
              <p className="text-2xs font-semibold text-ps-hint uppercase tracking-wider mb-1.5">Evidence</p>
              <ul className="space-y-1">
                {t.evidence.map((e, i) => (
                  <li key={i} className="flex items-start gap-1.5 text-sm text-ps-label">
                    <ChevronRight size={12} className="mt-0.5 text-ps-hint shrink-0" />
                    {e}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="mt-3 grid grid-cols-1 md:grid-cols-2 gap-2">
            <div>
              <p className="text-2xs font-semibold text-ps-hint uppercase tracking-wider">Why it matters</p>
              <p className="text-sm text-ps-label mt-0.5">{t.why_it_matters}</p>
            </div>
            <div>
              <p className="text-2xs font-semibold text-ps-hint uppercase tracking-wider">Recommended action</p>
              <p className="text-sm text-ps-label mt-0.5">{t.recommended_action}</p>
            </div>
          </div>

          <div className="mt-4 flex items-center gap-2">
            <Button variant="plain" size="none"
              onClick={() => acknowledge(t.id)}
              disabled={acting === t.id}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-sm font-medium hover:bg-gold-hover transition-colors disabled:opacity-50"
            >
              {acting === t.id ? <Loader2 size={13} className="animate-spin" /> : <CheckCircle2 size={13} />}
              Acknowledge
            </Button>
            <Button variant="plain" size="none"
              onClick={() => dismiss(t.id)}
              disabled={acting === t.id}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-ps-border text-ps-label text-sm font-medium hover:bg-ps-bg transition-colors disabled:opacity-50"
            >
              <XCircle size={13} />
              Dismiss
            </Button>
          </div>
        </div>
      ))}
    </div>
  );
}

// ── Tab: Profiles ─────────────────────────────────────────────────────────────

// Backend hard-caps this endpoint at 100 (routers/memory_intelligence.py) — request the max allowed. Whether the list was
// cut short is the server's `has_more`, never a comparison of the row count to this number (POST-A-262).
const PROFILES_FETCH_LIMIT = 100;

const percentOrDash = (share: number | null) => (share === null ? "—" : `${share.toFixed(0)}%`);

type ListWin = { hasMore: boolean; limit: number; maxLimit: number };

function ProfilesTab() {
  const [profiles, setProfiles] = useState<ClientProfile[]>([]);
  const [win, setWin] = useState<ListWin | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = () => {
    setLoading(true);
    (async () => {
      try {
        const res = await api.memory.listProfiles({ limit: String(PROFILES_FETCH_LIMIT) }) as { success?: boolean; data: unknown };
        const w = res.success === false ? null : readWindow<ClientProfile>(res.data, "profiles", PROFILES_FETCH_LIMIT);
        if (!w) throw new Error("Couldn't load client profiles.");
        setProfiles(w.rows);
        setWin({ hasMore: w.hasMore, limit: w.limit, maxLimit: w.maxLimit });
        setLoadError(null);
      } catch (e) {
        setProfiles([]);
        setWin(null);
        setLoadError(e instanceof Error ? e.message : "Couldn't load client profiles.");
      } finally {
        setLoading(false);
      }
    })();
  };

  useEffect(() => { load(); }, []);

  if (loading) return (
    <SectionPlaceholder label="Loading client profiles" shape="cards" rows={6} />
  );

  if (loadError) return (
    <div className="flex flex-col items-center justify-center py-20 text-ps-hint gap-3">
      <AlertTriangle size={40} className="text-state-problem" />
      <p className="font-medium text-state-problem">{loadError}</p>
      <button onClick={load} disabled={loading} className="text-sm px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label disabled:opacity-40">Retry</button>
    </div>
  );

  if (profiles.length === 0) return (
    <div className="flex flex-col items-center justify-center py-20 text-ps-hint gap-3">
      <User size={40} className="text-ps-border-strong" />
      <p className="font-medium text-ps-hint">No client profiles yet</p>
      <p className="text-sm">Run the memory pipeline to generate profiles.</p>
    </div>
  );

  return (
    <div>
      <p className="text-xs text-ps-hint mb-3">
        {profiles.length}{win?.hasMore ? "+" : ""} client profile{profiles.length === 1 ? "" : "s"}
      </p>
      {win && (
        <ListWindowNotice
          hasMore={win.hasMore}
          what={windowDescription(profiles.length, "client profiles", "first", "lowest compliance score first")}
          limit={win.limit}
          maxLimit={win.maxLimit}
        />
      )}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      {profiles.map((p) => {
        const scoreColor =
          p.compliance_score === null ? "text-ps-hint" :
          p.compliance_score >= 80 ? "text-sev-ok" :
          p.compliance_score >= 60 ? "text-sev-medium" : "text-sev-critical";
        return (
          <div key={p.id} className="bg-white rounded-xl border border-ps-border p-5 shadow-sm hover:shadow-md transition-shadow">
            <div className="flex items-center gap-2 mb-4">
              <div className="w-9 h-9 rounded-full bg-brand-light/30 flex items-center justify-center">
                <User size={16} className="text-brand" />
              </div>
              <div>
                <p className="text-sm font-semibold text-ps-ink truncate">{p.client_name ?? "Client"}</p>
                <p className="text-2xs text-ps-hint">
                  Updated {formatDate(p.last_computed_at)}
                </p>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="bg-ps-bg rounded-lg p-3">
                <p className="text-3xs font-semibold text-ps-hint uppercase tracking-wider">Compliance</p>
                <p className={`text-xl font-bold mt-0.5 ${scoreColor}`}>{percentOrDash(p.compliance_score)}</p>
              </div>
              <div className="bg-ps-bg rounded-lg p-3">
                <p className="text-3xs font-semibold text-ps-hint uppercase tracking-wider">Tasks finished</p>
                <p className="text-xl font-bold mt-0.5 text-brand">{percentOrDash(p.portal_engagement)}</p>
              </div>
              <div className="bg-ps-bg rounded-lg p-3">
                <p className="text-3xs font-semibold text-ps-hint uppercase tracking-wider">Tasks not late</p>
                <p className="text-xl font-bold mt-0.5 text-ps-body">{percentOrDash(p.doc_upload_reliability)}</p>
              </div>
              <div className="bg-ps-bg rounded-lg p-3">
                <p className="text-3xs font-semibold text-ps-hint uppercase tracking-wider">Days to finish a task</p>
                <p className="text-xl font-bold mt-0.5 text-ps-body">
                  {p.avg_response_time_days != null ? p.avg_response_time_days.toFixed(1) : "—"}
                </p>
              </div>
            </div>

            {p.recurring_issues.length > 0 && (
              <div className="mt-3">
                <p className="text-2xs font-semibold text-ps-hint uppercase tracking-wider mb-1">Recurring Issues</p>
                <div className="flex flex-wrap gap-1">
                  {p.recurring_issues.map((ri, i) => (
                    <span key={i} className="text-2xs px-2 py-0.5 rounded-full bg-state-attention-surface text-state-attention border border-state-attention-border">
                      {ri.type} ({ri.count}x)
                    </span>
                  ))}
                </div>
              </div>
            )}

            {p.missed_deadline_count > 0 && (
              <div className="mt-2 flex items-center gap-1.5 text-sm text-state-problem">
                <AlertTriangle size={13} />
                <span>{p.missed_deadline_count} missed deadline{p.missed_deadline_count !== 1 ? "s" : ""}</span>
              </div>
            )}
          </div>
        );
      })}
      </div>
    </div>
  );
}

// ── Tab: Anomalies ────────────────────────────────────────────────────────────

// The same server ceiling as the profiles (routers/memory_intelligence.py): the window asked for, and `has_more` is the server's.
const ANOMALIES_FETCH_LIMIT = 100;

function AnomaliesTab() {
  const [anomalies, setAnomalies] = useState<PatternAnomaly[]>([]);
  const [win, setWin] = useState<ListWin | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [acting, setActing] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      const res = await api.memory.listAnomalies({ status: "open", limit: String(ANOMALIES_FETCH_LIMIT) }) as { success?: boolean; data: unknown };
      const w = res.success === false ? null : readWindow<PatternAnomaly>(res.data, "anomalies", ANOMALIES_FETCH_LIMIT);
      if (!w) throw new Error("Couldn't load anomalies.");
      setAnomalies(w.rows);
      setWin({ hasMore: w.hasMore, limit: w.limit, maxLimit: w.maxLimit });
      setLoadError(null);
    } catch (e) {
      setAnomalies([]);
      setWin(null);
      setLoadError(e instanceof Error ? e.message : "Couldn't load anomalies.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const markReviewed = async (id: string) => {
    setActing(id);
    try {
      await api.memory.updateAnomalyStatus(id, "reviewed");
      setAnomalies((prev) => prev.filter((a) => a.id !== id));
    } finally {
      setActing(null);
    }
  };

  if (loading) return (
    <SectionPlaceholder label="Loading anomalies" shape="list" rows={5} />
  );

  if (loadError) return (
    <div className="flex flex-col items-center justify-center py-20 text-ps-hint gap-3">
      <AlertTriangle size={40} className="text-state-problem" />
      <p className="font-medium text-state-problem">{loadError}</p>
      <button onClick={load} disabled={loading} className="text-sm px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label disabled:opacity-40">Retry</button>
    </div>
  );

  if (anomalies.length === 0) return (
    <div className="flex flex-col items-center justify-center py-20 text-ps-hint gap-3">
      <ShieldAlert size={40} className="text-ps-border-strong" />
      <p className="font-medium text-ps-hint">No open anomalies</p>
      <p className="text-sm">Pattern analysis shows no unusual deviations.</p>
    </div>
  );

  return (
    <div className="space-y-3">
      <p className="text-xs text-ps-hint">
        {anomalies.length}{win?.hasMore ? "+" : ""} open anomal{anomalies.length === 1 ? "y" : "ies"}
      </p>
      {win && (
        <ListWindowNotice
          hasMore={win.hasMore}
          what={windowDescription(anomalies.length, "open anomalies", "latest")}
          limit={win.limit}
          maxLimit={win.maxLimit}
          elsewhere="Mark some of these reviewed and the next ones will appear."
        />
      )}
      {anomalies.map((a) => {
        const isSpike = a.actual_value > a.baseline_value;
        const DeviationIcon = isSpike ? TrendingUp : TrendingDown;
        const deviationColor = isSpike ? "text-state-attention" : "text-state-problem";
        return (
          <div key={a.id} className="bg-white rounded-xl border border-ps-border p-5 shadow-sm hover:shadow-md transition-shadow">
            <div className="flex items-start justify-between gap-3">
              <div className="flex-1">
                <div className="flex items-center gap-2 flex-wrap mb-1">
                  <span className="text-2xs font-medium px-2 py-0.5 rounded-full bg-ps-muted text-ps-body border border-ps-border">
                    {a.anomaly_type.replace(/_/g, " ")}
                  </span>
                  <span className="text-2xs text-ps-hint">{a.period}</span>
                </div>
                <h3 className="font-semibold text-ps-ink text-sm">{a.metric_name.replace(/_/g, " ")}</h3>
                <p className="text-sm text-ps-hint mt-0.5">{a.explanation}</p>
              </div>
              <div className={`flex items-center gap-1 font-bold text-lg ${deviationColor}`}>
                <DeviationIcon size={18} />
                {a.deviation_pct > 0 ? "+" : ""}{a.deviation_pct.toFixed(1)}%
              </div>
            </div>

            <div className="mt-3 grid grid-cols-3 gap-3 max-sm:grid-cols-1">
              <div className="bg-ps-bg rounded-lg p-3 text-center">
                <p className="text-3xs font-semibold text-ps-hint uppercase tracking-wider">Baseline</p>
                <p className="text-lg font-bold text-ps-body mt-0.5">{a.baseline_value.toFixed(1)}</p>
              </div>
              <div className="bg-ps-bg rounded-lg p-3 text-center">
                <p className="text-3xs font-semibold text-ps-hint uppercase tracking-wider">Actual</p>
                <p className={`text-lg font-bold mt-0.5 ${deviationColor}`}>{a.actual_value.toFixed(1)}</p>
              </div>
              <div className="bg-ps-bg rounded-lg p-3 text-center">
                <p className="text-3xs font-semibold text-ps-hint uppercase tracking-wider">Score</p>
                <p className="text-lg font-bold text-ps-body mt-0.5">{a.deviation_score.toFixed(2)}</p>
              </div>
            </div>

            {a.evidence.length > 0 && (
              <div className="mt-3 bg-ps-bg rounded-lg p-3">
                <p className="text-2xs font-semibold text-ps-hint uppercase tracking-wider mb-1.5">Evidence</p>
                <ul className="space-y-1">
                  {a.evidence.map((e, i) => (
                    <li key={i} className="flex items-start gap-1.5 text-sm text-ps-label">
                      <ChevronRight size={12} className="mt-0.5 text-ps-hint shrink-0" />
                      {e}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="mt-4">
              <Button variant="plain" size="none"
                onClick={() => markReviewed(a.id)}
                disabled={acting === a.id}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-sm font-medium hover:bg-gold-hover transition-colors disabled:opacity-50"
              >
                {acting === a.id ? <Loader2 size={13} className="animate-spin" /> : <CheckCircle2 size={13} />}
                Mark Reviewed
              </Button>
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

type Tab = "triggers" | "profiles" | "anomalies";

export default function MemoryPage() {
  const [activeTab, setActiveTab] = useState<Tab>("triggers");
  const [running, setRunning] = useState(false);
  const [pipelineMsg, setPipelineMsg] = useState<string | null>(null);

  const runPipeline = async () => {
    setRunning(true);
    setPipelineMsg(null);
    try {
      await api.memory.runPipeline();
      setPipelineMsg("Pipeline completed. Refresh to see updated data.");
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : "Pipeline run failed";
      setPipelineMsg(msg);
    } finally {
      setRunning(false);
    }
  };

  const tabs: { id: Tab; label: string; icon: React.ElementType }[] = [
    { id: "triggers", label: "Triggers", icon: AlertTriangle },
    { id: "profiles", label: "Client Profiles", icon: User },
    { id: "anomalies", label: "Anomalies", icon: TrendingUp },
  ];

  return (
    <div className="min-h-screen bg-ps-bg p-4 sm:p-6">
      {/* Header */}
      {/* Rule-based, and said so (ai-10). These profiles are aggregates of
          the firm's own records and the triggers and anomalies are
          threshold rules over them; no AI model reads them and nothing
          here feeds a prompt. "Semantic memory" described something that
          does not exist. */}
      <PageHeader
        icon={
          <div className="w-10 h-10 rounded-xl bg-brand flex items-center justify-center shadow">
            <Brain size={20} className="text-brand-light" />
          </div>
        }
        title="Practice Memory"
        subtitle="Client profiles, pattern triggers and anomaly checks — rule-based, computed from your own records"
        actions={
          <>
            {pipelineMsg && (
              <p className="text-sm text-ps-label bg-white px-3 py-1.5 rounded-lg border border-ps-border">
                {pipelineMsg}
              </p>
            )}
            <Button variant="plain" size="none"
              onClick={runPipeline}
              disabled={running}
              className="flex items-center gap-2 px-4 py-2 rounded-lg bg-gold text-brand-dark text-sm font-medium hover:bg-gold-hover transition-colors disabled:opacity-60"
            >
              {running ? (
                <Loader2 size={15} className="animate-spin" />
              ) : (
                <RefreshCw size={15} />
              )}
              {running ? "Running..." : "Run Pipeline"}
            </Button>
          </>
        }
        className="mb-6"
      />

      {/* Tabs. On a phone the three share the width, so the third is not pushed 21 pixels past a 360-pixel screen (POST-B-280). */}
      <div className="flex gap-1 bg-white border border-ps-border rounded-xl p-1 w-fit mb-6 shadow-sm max-sm:w-full">
        {tabs.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setActiveTab(id)}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-all max-sm:flex-1 max-sm:justify-center max-sm:gap-1.5 max-sm:px-2 ${
              activeTab === id
                ? "bg-brand text-white shadow"
                : "text-ps-hint hover:text-ps-body hover:bg-ps-bg"
            }`}
          >
            <Icon size={14} />
            {label}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <div>
        {activeTab === "triggers" && <TriggersTab />}
        {activeTab === "profiles" && <ProfilesTab />}
        {activeTab === "anomalies" && <AnomaliesTab />}
      </div>
    </div>
  );
}
