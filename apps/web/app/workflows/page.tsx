"use client";

import { Button } from "@/components/ui/button";
import React, { useEffect, useState, useCallback } from "react";
import {
  Play, Pause, CheckCircle2, Search, Zap, RefreshCw, Activity, Plus, Pencil, Archive, RotateCcw, Copy,
} from "lucide-react";
import Link from "next/link";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/services/formatting";
import { ATTENTION, BRAND, BRAND_SURFACE, HINT, MUTED, PROBLEM, READY } from "@/lib/design/tokens";
import { objectWithLists } from "@/lib/api/shape";
import { PageHeader } from "@/components/ui/page-header";
import { SectionPlaceholder } from "@/components/ui/page-frame";
import { usePermissions } from "@/lib/auth/AuthContext";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import {
  WorkflowBuilderDialog, RunForClientDialog, type BuilderOptions, type EditableTemplate,
} from "@/components/workflows/WorkflowBuilder";

// ── Types ────────────────────────────────────────────────────────────────────

interface WorkflowTemplate {
  id: string;
  name: string;
  description?: string;
  category: string;
  trigger_type: string;
  is_active: boolean;
  is_system: boolean;
  starter_key?: string | null;
  archived_at?: string | null;
  execution_count: number;
  success_count: number;
  failure_count: number;
  avg_duration_ms?: number;
  created_at: string;
  updated_at: string;
}

interface WorkflowInstance {
  id: string;
  template_id: string;
  trigger_event: string;
  status: string;
  started_at?: string;
  completed_at?: string;
}

interface WorkflowAnalytics {
  summary: {
    total_templates: number;
    total_executions: number;
    overall_success_rate: number;
    pending_approvals: number;
    unresolved_failures: number;
  };
  by_template: Array<{
    template_id: string;
    template_name: string;
    total_executions: number;
    successful: number;
    failed: number;
    success_rate: number;
    pending_approvals: number;
    executions_last_7_days: number;
  }>;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

const CATEGORY_COLORS: Record<string, string> = {
  gst:          "bg-ps-muted text-ps-body",
  tds:          "bg-ps-muted text-ps-body",
  onboarding:   "bg-ps-muted text-ps-body",
  compliance:   "bg-ps-muted text-ps-body",
  health:       "bg-ps-muted text-ps-body",
  relationship: "bg-ps-muted text-ps-body",
  lifecycle:    "bg-ps-muted text-ps-body",
  income_tax:   "bg-ps-muted text-ps-body",
  payroll:      "bg-ps-muted text-ps-body",
  mca:          "bg-ps-muted text-ps-body",
  accounting:   "bg-ps-muted text-ps-body",
  general:      "bg-ps-muted text-ps-body",
};

const TRIGGER_LABELS: Record<string, string> = {
  gst_due: "GST Due",
  tds_due: "TDS Due",
  itr_due: "ITR Due",
  roc_due: "ROC Due",
  client_created: "Client Created",
  client_archived: "Client Archived",
  client_health_changed: "Health Changed",
  client_risk_detected: "Risk Detected",
  lead_created: "Lead Created",
  proposal_sent: "Proposal Sent",
  onboarding_started: "Onboarding Started",
  onboarding_completed: "Onboarding Completed",
  renewal_due: "Renewal Due",
  relationship_created: "Relationship Created",
  conflict_detected: "Conflict Detected",
  ownership_changed: "Ownership Changed",
  health_score_below_threshold: "Low Health Score",
  health_alert_created: "Health Alert",
  ai_risk_detected: "AI Risk Detected",
  ai_opportunity_detected: "AI Opportunity",
  scheduled: "Scheduled",
  manual: "Started by hand for a client",
  compliance_deadline: "A compliance deadline is coming up",
  document_uploaded: "A document is uploaded",
};

function fmtDuration(ms?: number): string {
  if (!ms) return "—";
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60000) return `${Math.round(ms / 1000)}s`;
  if (ms < 3600000) return `${Math.round(ms / 60000)}m`;
  return `${Math.round(ms / 3600000)}h`;
}

function StatCard({ label, value, sub, color = BRAND }: { label: string; value: string | number; sub?: string; color?: string }) {
  return (
    <div className="bg-white border border-ps-border rounded-xl p-4 flex flex-col gap-1 shadow-sm">
      <span className="text-xs text-ps-label font-medium uppercase tracking-wide">{label}</span>
      <span className="text-2xl font-bold" style={{ color }}>{value}</span>
      {sub && <span className="text-xs text-ps-hint">{sub}</span>}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function WorkflowsPage() {
  const [templates, setTemplates] = useState<WorkflowTemplate[]>([]);
  const [analytics, setAnalytics] = useState<WorkflowAnalytics | null>(null);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no workflows exist" — a masked
  // failure previously rendered "No workflows found — Create a workflow to
  // start automating," which is false when the fetch simply failed.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [toggling, setToggling] = useState<string | null>(null);
  const [toggleError, setToggleError] = useState<string | null>(null);
  const [tab, setTab] = useState<"templates" | "instances" | "analytics">("templates");
  // The statistics are counts over every run of the firm, whichever client it was for, and the server reads them with
  // analytics:read (Manager and above by default; POST-A-543). Somebody without it is not asked for them and is not shown
  // the tiles or the tab: a tile reading 0 would be a statement about the firm, and nothing is known about the firm here.
  const { can } = usePermissions();
  const mayReadStats = can("analytics", "read");
  const mayWrite = can("task", "write");
  // The builder (POST-A-200): what it may offer comes from the server, so it never offers a trigger nothing fires.
  const [options, setOptions] = useState<BuilderOptions | null>(null);
  const [optionsError, setOptionsError] = useState<string | null>(null);
  const [editing, setEditing] = useState<EditableTemplate | "new" | null>(null);
  const [running, setRunning] = useState<WorkflowTemplate | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params: Record<string, string> = {};
      if (category !== "all") params.category = category;
      if (search) params.search = search;
      if (showArchived) params.include_archived = "true";
      const [tplRes, analyticsRes, optionsRes] = await Promise.all([
        api.workflowEngine.listTemplates(params) as Promise<{ data: { templates: WorkflowTemplate[] } }>,
        mayReadStats ? api.workflowEngine.analytics() as Promise<{ data: WorkflowAnalytics }> : Promise.resolve(null),
        (api.workflowEngine.builderOptions() as Promise<{ data: BuilderOptions }>).catch((e: unknown) => {
          setOptionsError(e instanceof Error ? e.message : "What the workflow builder offers could not be read.");
          return null;
        }),
      ]);
      setTemplates(tplRes.data?.templates || []);
      if (optionsRes?.data) {
        setOptions(objectWithLists<BuilderOptions>(optionsRes.data, "triggers", "step_kinds", "deadline_kinds", "starters") || null);
        setOptionsError(null);
      }
      setAnalytics(analyticsRes ? objectWithLists<WorkflowAnalytics>(analyticsRes.data, "by_template") || null : null);
      setLoadError(null);
    } catch (e) {
      setTemplates([]);
      setLoadError(e instanceof Error ? e.message : "Couldn't load workflows. Please try again.");
    } finally {
      setLoading(false);
    }
  }, [search, category, mayReadStats, showArchived]);

  useEffect(() => { load(); }, [load]);

  const toggle = async (id: string) => {
    setToggling(id);
    setToggleError(null);
    try {
      await api.workflowEngine.toggleTemplate(id);
      setTemplates((prev: WorkflowTemplate[]) => prev.map((t: WorkflowTemplate) => t.id === id ? { ...t, is_active: !t.is_active } : t));
    } catch (e) {
      setToggleError(e instanceof Error ? e.message : "Couldn't update the workflow. Please try again.");
    } finally {
      setToggling(null);
    }
  };

  const openEditor = async (id: string) => {
    setToggleError(null);
    try {
      const res = await api.workflowEngine.getTemplate(id) as { data?: EditableTemplate };
      if (!res?.data) throw new Error("The workflow could not be read.");
      setEditing(res.data);
    } catch (e) {
      setToggleError(e instanceof Error ? e.message : "The workflow could not be read. Please try again.");
    }
  };

  const setArchived = async (id: string, archive: boolean) => {
    setToggleError(null);
    try {
      const res = archive ? await api.workflowEngine.archiveTemplate(id) : await api.workflowEngine.restoreTemplate(id);
      const answer = res as { success?: boolean; error?: string | null } | null;
      if (answer && answer.success === false) throw new Error(answer.error || "The workflow could not be changed.");
      setNotice(archive ? "Archived. Its runs stay on record, and it starts nothing." : "Restored, paused.");
      await load();
    } catch (e) {
      setToggleError(e instanceof Error ? e.message : "The workflow could not be changed. Please try again.");
    }
  };

  const duplicate = async (template: WorkflowTemplate) => {
    setToggleError(null);
    try {
      const res = await api.workflowEngine.duplicateTemplate(template.id);
      if (res?.success === false || !res?.data) throw new Error(res?.error || "The workflow could not be copied.");
      setNotice(`"${res.data.name}" added, paused. Edit it, then switch it on.`);
      await load();
    } catch (e) {
      setToggleError(e instanceof Error ? e.message : "The workflow could not be copied. Please try again.");
    }
  };

  const installStarters = async () => {
    setToggleError(null);
    try {
      const res = await api.workflowEngine.installStarters() as { success?: boolean; error?: string | null; data?: { installed?: number } };
      if (res?.success === false) throw new Error(res.error || "The starter workflows could not be installed.");
      const n = res?.data?.installed ?? 0;
      setNotice(n > 0 ? `${n} starter workflow${n === 1 ? "" : "s"} installed, paused. Switch on the ones you want.` : "The starter workflows were already installed.");
      await load();
    } catch (e) {
      setToggleError(e instanceof Error ? e.message : "The starter workflows could not be installed. Please try again.");
    }
  };

  const startersToInstall = (options?.starters ?? []).filter((st) => !st.installed);

  const filtered = templates.filter((t: WorkflowTemplate) => {
    const q = search.toLowerCase();
    return !q || t.name.toLowerCase().includes(q) || (t.description || "").toLowerCase().includes(q);
  });

  const summary = analytics?.summary;

  return (
    <div className="min-h-screen bg-ps-bg">
      {/* Header */}
      <div className="bg-white border-b border-ps-border px-4 sm:px-6 py-4">
        <PageHeader
          title="Workflow Automation"
          subtitle="Automate firm operations across compliance, onboarding, and more"
          actions={
            <div className="flex items-center gap-2">
              <Link
                href="/workflows/approvals"
                className="flex items-center gap-1.5 px-3 py-2 text-sm border border-ps-border rounded-lg bg-white hover:bg-ps-bg text-ps-label"
              >
                <CheckCircle2 size={14} />
                Approvals
                {summary?.pending_approvals ? (
                  <span className="ml-1 bg-state-attention text-white text-xs rounded-full px-1.5 py-0.5 font-semibold">
                    {summary.pending_approvals}
                  </span>
                ) : null}
              </Link>
              <button
                onClick={load}
                className="flex items-center gap-1.5 px-3 py-2 text-sm border border-ps-border rounded-lg bg-white hover:bg-ps-bg text-ps-label"
              >
                <RefreshCw size={14} />
                Refresh
              </button>
              {mayWrite && options && (
                <Button variant="default" size="sm" onClick={() => setEditing("new")} className="gap-1.5">
                  <Plus size={14} /> New workflow
                </Button>
              )}
            </div>
          }
        />
      </div>

      <div className="px-4 sm:px-6 py-6 max-w-ps-data mx-auto space-y-6">

        {/* Summary stats: the firm's own counts, for whoever may read them; a dash until they have been read, never a 0. */}
        {mayReadStats && (
          <div className="grid grid-cols-2 md:grid-cols-5 gap-4" data-workflow-stats="">
            <StatCard label="Total Workflows" value={summary ? summary.total_templates : "—"} />
            <StatCard label="Total Executions" value={summary ? summary.total_executions : "—"} sub="all time" />
            <StatCard label="Success Rate" value={summary ? `${summary.overall_success_rate}%` : "—"} color={READY} />
            <StatCard label="Pending Approvals" value={summary ? summary.pending_approvals : "—"} color={ATTENTION} />
            <StatCard label="Unresolved Failures" value={summary ? summary.unresolved_failures : "—"} color={PROBLEM} />
          </div>
        )}

        {/* Tabs */}
        <div className="flex gap-1 border-b border-ps-border ps-tabs">
          {(["templates", "instances", "analytics"] as const).filter((t) => t !== "analytics" || mayReadStats).map(t => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`px-4 py-2 text-sm font-medium capitalize border-b-2 transition-colors ${
                tab === t
                  ? "border-brand text-brand"
                  : "border-transparent text-ps-label hover:text-ps-body"
              }`}
            >
              {t}
            </button>
          ))}
        </div>

        {/* Filters */}
        {tab === "templates" && (
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative min-w-[12rem] flex-1 max-w-sm">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-ps-hint" />
              <input aria-label="Search workflows"
                type="text"
                placeholder="Search workflows..."
                value={search}
                onChange={(e: React.ChangeEvent<HTMLInputElement>) => setSearch(e.target.value)}
                className="w-full pl-9 pr-3 py-2 text-sm border border-ps-border rounded-lg bg-white focus:outline-none focus:ring-2 focus:ring-brand/20"
              />
            </div>
            <select
              aria-label="Filter templates by category"
              value={category}
              onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setCategory(e.target.value)}
              className="px-3 py-2 text-sm border border-ps-border rounded-lg bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-brand"
            >
              <option value="all">All Categories</option>
              {["gst","tds","onboarding","compliance","health","relationship","lifecycle","income_tax","payroll","mca","accounting"].map(c => (
                <option key={c} value={c}>{c.charAt(0).toUpperCase() + c.slice(1).replace("_"," ")}</option>
              ))}
            </select>
            <label className="flex items-center gap-2 text-sm text-ps-label">
              <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
              Show archived
            </label>
          </div>
        )}

        {notice && (
          <div role="status" className="flex items-center justify-between gap-2 rounded-lg border border-state-ready-border bg-state-ready-surface px-3 py-2">
            <p className="text-xs text-state-ready">{notice}</p>
            <button onClick={() => setNotice(null)} className="shrink-0 text-xs text-state-ready hover:underline">Dismiss</button>
          </div>
        )}
        {optionsError && (
          <p role="alert" className="text-xs text-state-problem">{optionsError} New workflows cannot be made until it is read; reload to try again.</p>
        )}
        {tab === "templates" && mayWrite && startersToInstall.length > 0 && (
          <div className="rounded-xl border border-ps-border bg-white p-4 shadow-sm" data-workflow-starters="">
            <p className="text-sm font-semibold text-ps-body">
              {startersToInstall.length === 6 ? "Six CA starter workflows are ready to install" : `${startersToInstall.length} starter workflows are not installed yet`}
            </p>
            <p className="mt-1 text-xs text-ps-label">
              {startersToInstall.map((st) => st.name).join(", ")}. Each lays out a return&apos;s work as tasks for the client. They install
              paused: none starts by itself until you switch it on.
            </p>
            <Button variant="outline" size="sm" className="mt-3" onClick={() => installStarters()}>Install the starter workflows</Button>
          </div>
        )}

        {/* Templates Tab */}
        {toggleError && (
          <div role="alert" className="mb-3 flex items-center justify-between gap-2 bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2">
            <p className="text-xs text-state-problem">{toggleError}</p>
            <button onClick={() => setToggleError(null)} className="text-xs text-state-problem hover:underline shrink-0">Dismiss</button>
          </div>
        )}
        {tab === "templates" && (
          loading ? (
            <SectionPlaceholder label="Loading workflows" shape="cards" rows={6} />
          ) : loadError ? (
            <div className="text-center py-16">
              <p className="text-sm text-state-problem font-medium">{loadError}</p>
              <button onClick={() => load()} className="mt-3 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">Retry</button>
            </div>
          ) : filtered.length === 0 ? (
            <EmptyState
              icon={<Zap size={40} className="text-ps-disabled" />}
              title={search || category !== "all" ? "No workflow matches this search" : "The firm has no workflows yet"}
              description="Make one with New workflow, or install the CA starter workflows above. A workflow lays out work as tasks, notifications, approvals and waits."
              action={options ? (
                <EmptyStateActions>
                  <EmptyStateAction requires={["task", "write"]} icon={<Plus size={14} />} label="New workflow" onClick={() => setEditing("new")} />
                </EmptyStateActions>
              ) : undefined}
            />
          ) : (
            <div className="grid gap-4">
              {filtered.map((template: WorkflowTemplate) => {
                const analyticsRow = analytics?.by_template?.find((a: WorkflowAnalytics["by_template"][number]) => a.template_id === template.id);
                return (
                  <div key={template.id} className="bg-white border border-ps-border rounded-xl p-5 hover:shadow-sm transition-shadow">
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
                      <div className="flex items-start gap-3 flex-1 min-w-0">
                        <div className="mt-0.5 w-9 h-9 rounded-lg flex items-center justify-center flex-shrink-0"
                          style={{ backgroundColor: template.is_active ? BRAND_SURFACE : MUTED }}>
                          <Zap size={16} style={{ color: template.is_active ? BRAND : HINT }} />
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-semibold text-brand text-sm">{template.name}</span>
                            {template.is_system && (
                              <span className="text-3xs bg-brand-surface text-brand px-2 py-0.5 rounded-full font-medium">SYSTEM</span>
                            )}
                            {template.starter_key && (
                              <span className="text-3xs bg-ps-muted text-ps-body px-2 py-0.5 rounded-full font-medium">STARTER</span>
                            )}
                            {template.archived_at && (
                              <span className="text-3xs bg-ps-muted text-ps-label px-2 py-0.5 rounded-full font-medium">ARCHIVED</span>
                            )}
                            <span className={`text-3xs px-2 py-0.5 rounded-full font-medium ${CATEGORY_COLORS[template.category] || CATEGORY_COLORS.general}`}>
                              {template.category.toUpperCase().replace("_", " ")}
                            </span>
                          </div>
                          {template.description && (
                            <p className="text-xs text-ps-label mt-1 line-clamp-1">{template.description}</p>
                          )}
                          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-2 text-xs text-ps-hint">
                            <span className="flex items-center gap-1">
                              <Activity size={11} />
                              Trigger: <strong className="text-ps-label">{TRIGGER_LABELS[template.trigger_type] || template.trigger_type}</strong>
                            </span>
                            <span>{analyticsRow?.total_executions ?? template.execution_count} executions</span>
                            {analyticsRow && analyticsRow.total_executions > 0 && (
                              <span className={analyticsRow.success_rate >= 90 ? "text-sev-ok" : analyticsRow.success_rate >= 70 ? "text-sev-medium" : "text-sev-critical"}>
                                {analyticsRow.success_rate}% success
                              </span>
                            )}
                            <span>Avg: {fmtDuration(template.avg_duration_ms)}</span>
                          </div>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 sm:justify-end sm:flex-shrink-0">
                        {mayWrite && !template.is_system && !template.archived_at && (
                          <>
                            <Button variant="plain" size="none" spinner={false} onClick={() => setRunning(template)}
                              className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-lg border border-ps-border bg-white text-ps-label hover:bg-ps-bg">
                              <Play size={11} /> Run for a client
                            </Button>
                            {options && (
                              <Button variant="plain" size="none" spinner={false} onClick={() => openEditor(template.id)}
                                className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-lg border border-ps-border bg-white text-ps-label hover:bg-ps-bg">
                                <Pencil size={11} /> Edit
                              </Button>
                            )}
                            <Button variant="plain" size="none" aria-label={`Duplicate ${template.name}`} onClick={() => duplicate(template)}
                              className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-lg border border-ps-border bg-white text-ps-label hover:bg-ps-bg">
                              <Copy size={11} /> Duplicate
                            </Button>
                            <Button variant="plain" size="none" onClick={() => setArchived(template.id, true)}
                              className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-lg border border-ps-border bg-white text-ps-label hover:bg-ps-bg">
                              <Archive size={11} /> Archive
                            </Button>
                          </>
                        )}
                        {mayWrite && template.archived_at && (
                          <Button variant="plain" size="none" onClick={() => setArchived(template.id, false)}
                            className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-lg border border-ps-border bg-white text-ps-label hover:bg-ps-bg">
                            <RotateCcw size={11} /> Restore
                          </Button>
                        )}
                        {analyticsRow?.pending_approvals ? (
                          <span className="text-xs bg-state-attention-surface text-state-attention px-2 py-0.5 rounded-full font-medium">
                            {analyticsRow.pending_approvals} pending
                          </span>
                        ) : null}
                        {/* Toggle active: a workflow started by hand has nothing to switch on (POST-A-200). */}
                        {template.trigger_type !== "manual" && (
                        <Button variant="plain" size="none" spinner={false}
                          onClick={() => toggle(template.id)}
                          disabled={toggling === template.id || template.is_system || Boolean(template.archived_at)}
                          className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg border font-medium transition-colors ${
                            template.is_active
                              ? "bg-state-ready-surface text-state-ready border-state-ready-border hover:bg-state-ready-hover"
                              : "bg-ps-muted text-ps-label border-ps-border hover:bg-ps-border"
                          } ${template.is_system ? "opacity-50 cursor-not-allowed" : ""}`}
                          title={template.is_system ? "System workflows cannot be toggled" : undefined}
                        >
                          {template.is_active ? <><Play size={11} /> Active</> : <><Pause size={11} /> Inactive</>}
                        </Button>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )
        )}

        {/* Analytics Tab */}
        {tab === "analytics" && analytics && (
          <div className="space-y-4">
            <div className="overflow-hidden rounded-xl border border-ps-border bg-white shadow-sm">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-ps-border bg-ps-bg">
                    {["Workflow", "Total Runs", "Successful", "Failed", "Success Rate", "Avg Duration", "Last 7 Days"].map(h => (
                      <th key={h} className="px-4 py-3 text-left text-xs font-semibold text-ps-label uppercase tracking-wide">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {analytics.by_template.map((row: WorkflowAnalytics["by_template"][number], i: number) => (
                    <tr key={row.template_id} className={`border-b border-ps-border hover:bg-ps-bg ${i % 2 === 0 ? "" : "bg-ps-bg"}`}>
                      <td className="px-4 py-3 font-medium text-brand">{row.template_name}</td>
                      <td className="px-4 py-3 text-ps-body">{row.total_executions}</td>
                      <td className="px-4 py-3 text-state-ready font-medium">{row.successful}</td>
                      <td className="px-4 py-3 text-state-problem font-medium">{row.failed}</td>
                      <td className="px-4 py-3">
                        <span className={`font-semibold ${row.success_rate >= 90 ? "text-sev-ok" : row.success_rate >= 70 ? "text-sev-medium" : "text-sev-critical"}`}>
                          {row.success_rate}%
                        </span>
                      </td>
                      <td className="px-4 py-3 text-ps-label">
                        {fmtDuration(templates.find((t: WorkflowTemplate) => t.id === row.template_id)?.avg_duration_ms)}
                      </td>
                      <td className="px-4 py-3 text-ps-body">{row.executions_last_7_days}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* Instances Tab */}
        {tab === "instances" && <WorkflowInstancesTab />}
      </div>
      {editing && options && (
        <WorkflowBuilderDialog
          options={options}
          template={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); setNotice("Workflow saved."); load(); }}
        />
      )}
      {running && (
        <RunForClientDialog
          template={running}
          onClose={() => setRunning(null)}
          onStarted={(message) => { setRunning(null); setNotice(message); }}
        />
      )}
    </div>
  );
}

function WorkflowInstancesTab() {
  const [instances, setInstances] = useState<WorkflowInstance[]>([]);
  const [status, setStatus] = useState("all");
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no runs yet" — a masked failure
  // previously rendered "No workflow runs found" identically to a
  // genuinely empty instance log.
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params: Record<string, string> = {};
      if (status !== "all") params.status = status;
      const res = (await api.workflowEngine.listInstances(params)) as { data: { instances: WorkflowInstance[] } };
      setInstances(res.data?.instances || []);
      setLoadError(null);
    } catch (e) {
      setInstances([]);
      setLoadError(e instanceof Error ? e.message : "Couldn't load workflow runs. Please try again.");
    } finally {
      setLoading(false);
    }
  }, [status]);

  useEffect(() => { load(); }, [load]);

  const STATUS_STYLES: Record<string, string> = {
    completed: "bg-state-ready-surface text-state-ready",
    failed: "bg-state-problem-surface text-state-problem",
    running: "bg-state-working-surface text-state-working",
    pending: "bg-ps-muted text-ps-label",
    cancelled: "bg-state-done-surface text-state-done",
    waiting_approval: "bg-state-attention-surface text-state-attention",
    // A run waiting out a delay step (POST-A-204): the per-minute tick takes it up when its moment has passed.
    waiting_delay: "bg-state-working-surface text-state-working",
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <select
          aria-label="Filter runs by status"
          value={status}
          onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setStatus(e.target.value)}
          className="px-3 py-2 text-sm border border-ps-border rounded-lg bg-white"
        >
          <option value="all">All Statuses</option>
          {["pending","running","completed","failed","cancelled","waiting_approval","waiting_delay"].map(s => (
            <option key={s} value={s}>{s.replace("_"," ")}</option>
          ))}
        </select>
      </div>
      {loading ? (
        <SectionPlaceholder label="Loading workflow runs" rows={6} cols={5} />
      ) : loadError ? (
        <div className="text-center py-12">
          <p className="text-sm text-state-problem font-medium">{loadError}</p>
          <button onClick={() => load()} className="mt-3 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">Retry</button>
        </div>
      ) : instances.length === 0 ? (
        <div className="text-center py-12 text-ps-hint">No workflow runs found</div>
      ) : (
        <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-ps-border bg-ps-bg">
                {["Instance ID", "Trigger", "Status", "Started", "Duration"].map(h => (
                  <th key={h} className="px-4 py-3 text-left text-xs font-semibold text-ps-label uppercase tracking-wide">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {instances.map((inst: WorkflowInstance) => (
                <tr key={inst.id} className="border-b border-ps-border hover:bg-ps-bg">
                  <td className="px-4 py-3 font-mono text-xs text-ps-label">{inst.id.slice(0,12)}...</td>
                  <td className="px-4 py-3 text-ps-body">{TRIGGER_LABELS[inst.trigger_event] || inst.trigger_event}</td>
                  <td className="px-4 py-3">
                    <span className={`text-xs px-2 py-0.5 rounded-full font-medium capitalize ${STATUS_STYLES[inst.status] || "bg-ps-muted text-ps-label"}`}>
                      {inst.status.replace("_"," ")}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-ps-label text-xs">{formatDateTime(inst.started_at)}</td>
                  <td className="px-4 py-3 text-ps-label text-xs">
                    {inst.completed_at && inst.started_at
                      ? fmtDuration(new Date(inst.completed_at).getTime() - new Date(inst.started_at).getTime())
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

