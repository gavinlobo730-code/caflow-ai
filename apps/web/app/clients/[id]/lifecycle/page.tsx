"use client";

import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useState, useEffect, useCallback } from "react";
import { Plus, X, CheckCircle, Clock } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { formatDate } from "@/lib/dates/format";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { CardGridSkeleton, TableSkeleton } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { formatPaise } from "@/lib/money/format";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { objectOrNull } from "@/lib/api/shape";
import { DateInput } from "@/components/ui/date-input";
import { Input } from "@/components/ui/field";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { doingOf, failureSentence, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import { statusWords } from "@/lib/text/statusWords";
import type { Body } from "@/lib/api/contract";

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

interface OnboardingTask {
  id: string;
  task_name: string;
  status: "pending" | "in_progress" | "done" | "skipped";
  sort_order: number;
  description?: string;
}

interface OnboardingWorkflow {
  id: string;
  client_id: string;
  status: "in_progress" | "completed" | "pending" | "cancelled";
  created_at: string;
  completed_at?: string;
  tasks?: OnboardingTask[];
}

interface Renewal {
  id: string;
  financial_year: string;
  service_type?: string;
  renewal_date?: string;
  fee_paise: number;
  status: string;
  assigned_to?: string;
}

interface ApiResponse<T> {
  success: boolean;
  data: T;
  error: string | null;
}

const TASK_STATUS_COLORS: Record<string, string> = {
  pending:     "bg-ps-muted text-ps-label",
  in_progress: "bg-state-working-surface text-state-working",
  done:        "bg-state-ready-surface text-state-ready",
  skipped:     "bg-state-done-surface text-state-done",
};

const RENEWAL_STATUS_COLORS: Record<string, string> = {
  pending:  "bg-state-attention-surface text-state-attention",
  accepted: "bg-state-ready-surface text-state-ready",
  expired:  "bg-state-problem-surface text-state-problem",
  rejected: "bg-state-problem-surface text-state-problem",
  sent:     "bg-state-working-surface text-state-working",
};

function paiseToCurrency(p: number) {
  // D5: two decimals. `toLocaleString("en-IN")` with no options
  // defaults to maximumFractionDigits 3 and minimumFractionDigits 0, so a
  // paise figure came out as ₹1,18,000.5 — and with Math.floor/trunc in
  // front of it, as ₹1,18,000 with the paise gone. A column where some rows
  // carry paise and some do not cannot be added up by eye.
  return formatPaise(p);
}

export default function ClientLifecyclePage() {
  const mayRun = usePermissions().can("client", "write");
  const { clientId } = useClientNav();
  const [workflows, setWorkflows] = useState<OnboardingWorkflow[]>([]);
  const [renewals, setRenewals] = useState<Renewal[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [creatingWorkflow, setCreatingWorkflow] = useState(false);
  const [renewalModal, setRenewalModal] = useState(false);
  // The renewal date is optional and a blank one is saved as "no date": text that is not a date read as blank, so a renewal meant to fall due
  // on a date was recorded with none and nothing said (frontend_ux-19). The sentence is shown in the modal once a save has been tried.
  const renewalDates = useDateProblems();
  const renewalRefusal = useDateRefusal(renewalDates.first);
  const [renewalForm, setRenewalForm] = useState({
    financial_year: "", service_type: "", renewal_date: "", value_paise: "", notes: "",
  });
  const [savingRenewal, setSavingRenewal] = useState(false);
  // Per-workflow, not a single flag: several cards can be on screen at once
  // and cancelling one must not disable the Cancel button on another.
  const [cancellingWorkflowId, setCancellingWorkflowId] = useState<string | null>(null);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = creatingWorkflow || savingRenewal || cancellingWorkflowId !== null;

  const loadAll = useCallback(async () => {
    if (!clientId) return;
    setLoading(true);
    setError(null);
    try {
      // Direct Supabase reads (not api/lifecycle/onboarding + api/lifecycle/renewals) —
      // plain client-scoped selects with no server-side computation, so routing
      // them through the FastAPI backend only adds a cold-start hit.
      const db = getSupabaseClient();
      const [{ data: wfData, error: wfError }, { data: rnData, error: rnError }] = await Promise.all([
        // Mirrors routers/lifecycle.py's list_onboarding: workflows + their
        // tasks, scoped to this client, newest first.
        db
          .from("onboarding_workflows")
          // ALIASED to `tasks`, the key this page (and the create endpoint's
          // response) read. Unaliased, PostgREST returns the embed as
          // `onboarding_tasks`, so every workflow rendered "0/0 tasks" with no
          // task list — its ten tasks existed and could not be seen or ticked.
          .select("*, tasks:onboarding_tasks(*)")
          .eq("client_id", clientId)
          .order("created_at", { ascending: false }),
        // FIX: list_renewals has no client_id filter at all — it fetches up to
        // 2000 renewal rows for the ENTIRE FIRM and the old code filtered down
        // to this client afterward client-side. Scope the query itself instead
        // (renewals.client_id is a real column — see migration
        // 059_phase7_8_9_intelligence_layer.sql and create_renewal's insert).
        // selectAll pages past PostgREST's row cap, so there's no longer any
        // need for the old "generously high limit + capped-fetch" workaround.
        selectAll<Renewal>(() =>
          db
            .from("renewals")
            .select("*")
            .eq("client_id", clientId)
            .order("renewal_date")
            .order("id")),
      ]);
      if (wfError) throw wfError;
      if (rnError) throw rnError;
      setWorkflows((wfData as OnboardingWorkflow[]) ?? []);
      setRenewals(rnData ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function handleCreateWorkflow() {
    // A workflow cannot be deleted from here, so a stray (or double) click
    // leaves a permanent row — every other create on this platform asks first.
    const ok = await confirmDialog({
      title: "Start a new onboarding workflow?",
      message: "This creates the standard 10-step onboarding checklist for this client. It can't be removed afterwards.",
      confirmLabel: "Start onboarding",
    });
    if (!ok) return;
    setCreatingWorkflow(true);
    try {
      const json: ApiResponse<OnboardingWorkflow> = await apiFetch("/api/lifecycle/onboarding", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId } satisfies Body<"POST /api/lifecycle/onboarding">),
      });
      if (!json.success) throw new Error(json.error ?? "Failed to create workflow");
      const created = objectOrNull<OnboardingWorkflow>(json.data);
      if (!created) throw new Error("The new workflow came back in a form this screen cannot read. Reload to see it.");
      setWorkflows((prev) => [created, ...prev]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create workflow");
    } finally {
      setCreatingWorkflow(false);
    }
  }

  async function handleCancelWorkflow(workflowId: string) {
    // Soft-cancel only — routers/lifecycle.py's PATCH .../status never
    // deletes the row, so this confirm is about the workflow no longer being
    // tracked, not about losing its history.
    const ok = await confirmDialog({
      title: "Cancel this onboarding workflow?",
      message: "The checklist and its progress stay on record, but this workflow will no longer count as in progress. This can't be undone from here.",
      confirmLabel: "Cancel onboarding",
    });
    if (!ok) return;
    setCancellingWorkflowId(workflowId);
    try {
      const json: ApiResponse<OnboardingWorkflow> = await apiFetch(
        `/api/lifecycle/onboarding/${workflowId}/status`,
        { method: "PATCH", body: JSON.stringify({ status: "cancelled" } satisfies Body<"PATCH /api/lifecycle/onboarding/{workflow_id}/status">) }
      );
      if (!json.success) throw new Error(json.error ?? "Failed to cancel workflow");
      setWorkflows((prev) =>
        prev.map((wf) => (wf.id === workflowId ? { ...wf, status: "cancelled" } : wf))
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to cancel workflow");
    } finally {
      setCancellingWorkflowId(null);
    }
  }

  async function handleUpdateTask(workflowId: string, taskId: string, status: string) {
    try {
      const json: ApiResponse<OnboardingTask> = await apiFetch(
        `/api/lifecycle/onboarding/${workflowId}/tasks/${taskId}`,
        { method: "PATCH", body: JSON.stringify({ status } satisfies Body<"PATCH /api/lifecycle/onboarding/{workflow_id}/tasks/{task_id}">) }
      );
      if (!json.success) {
        // Said, not dropped (POST-A-515): the checklist kept showing the old status and nothing told the person the change was refused.
        setError(json.error ?? "Couldn't update the task.");
        return;
      }
      setWorkflows((prev) =>
        prev.map((wf) =>
          wf.id === workflowId
            ? { ...wf, tasks: (wf.tasks ?? []).map((t) => (t.id === taskId ? { ...t, status: status as OnboardingTask["status"] } : t)) }
            : wf
        )
      );
    } catch (e) {
      // Said, not swallowed: the change to the task may have gone through, and the screen would show the old status as if it had not.
      setError(failureSentence(e, "Couldn't update the task.", "write"));
    }
  }

  /** What became of a renewal: sent, accepted or declined. */
  async function renewalIs(renewal: Renewal, status: "sent" | "accepted" | "rejected") {
    setError(null);
    try {
      const json: ApiResponse<Renewal> = await apiFetch(`/api/lifecycle/renewals/${renewal.id}/status`, {
        method: "PATCH", body: JSON.stringify({ status } satisfies Body<"PATCH /api/lifecycle/renewals/{renewal_id}/status">),
      });
      const saved = json.success ? objectOrNull<Renewal>(json.data) : null;
      if (!saved) throw new Error(json.error ?? "The renewal was not changed.");
      setRenewals((prev) => prev.map((r) => (r.id === renewal.id ? { ...r, ...saved } : r)));
    } catch (e) {
      setError(e instanceof Error ? e.message : "The renewal was not changed.");
    }
  }

  async function handleSaveRenewal() {
    if (!renewalForm.financial_year || !renewalForm.service_type) return;
    if (renewalDates.first) { renewalRefusal.refuse(); return; }
    // Through the one parser. parseInt(x, 10) * 100 read "1,25,000" as ₹1 and
    // "15000.50" as ₹15,000 — and the field is named value_paise while holding
    // the rupees the CA typed, which is what made the truncation invisible.
    const valuePaise = paiseFromRupeeInput(renewalForm.value_paise.replace(/[\s₹]/g, ""));
    if (valuePaise === null) {
      setError("Value isn't an amount — enter rupees, like 15000 or 15000.50.");
      return;
    }
    setSavingRenewal(true);
    try {
      const json: ApiResponse<Renewal> = await apiFetch("/api/lifecycle/renewals", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          financial_year: renewalForm.financial_year,
          service_type: renewalForm.service_type,
          renewal_date: renewalForm.renewal_date || null,
          value_paise: valuePaise,
          notes: renewalForm.notes || null,
        } satisfies Body<"POST /api/lifecycle/renewals">),
      });
      if (!json.success) throw new Error(json.error ?? "Failed to save");
      const created = objectOrNull<Renewal>(json.data);
      if (!created) throw new Error("The new renewal came back in a form this screen cannot read. Reload to see it.");
      setRenewals((prev) => [created, ...prev]);
      setRenewalModal(false);
      setRenewalForm({ financial_year: "", service_type: "", renewal_date: "", value_paise: "", notes: "" });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save renewal");
    } finally {
      setSavingRenewal(false);
    }
  }

  if (loading) {
    return (
      <div className="p-4 sm:p-6 space-y-6">
        {/* Onboarding Workflows — cards (status + progress + task list) */}
        <CardGridSkeleton count={2} className="sm:grid-cols-1 lg:grid-cols-1" />
        {/* Renewals — table (Service, FY, Renewal Date, Value, Status) */}
        <TableSkeleton cols={5} rows={4} />
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 space-y-6">
      <PageHeader
        title="Lifecycle"
        subtitle="Onboarding workflows and renewals"
        actions={mayRun && (
          <Button variant="plain" size="none" spinner={false}
            onClick={handleCreateWorkflow}
            disabled={actionInFlight}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-md hover:bg-gold-hover disabled:opacity-50"
          >
            <Plus size={12} /> New Onboarding
          </Button>
        )}
      />

      {error && <Callout tone="problem">{error}</Callout>}

      {/* Onboarding Workflows */}
      <div>
        <h2 className="text-sm font-semibold text-brand mb-3">
          Onboarding Workflows
          <span className="ml-2 text-xs text-ps-hint font-normal">({workflows.length})</span>
        </h2>
        {workflows.length === 0 ? (
          <Card className="bg-white border border-ps-border">
            <EmptyState
              title="No onboarding workflows yet"
              description="Start the standard 10-step onboarding checklist for this client and tick the steps off as they are done."
              action={
                <EmptyStateActions>
                  <EmptyStateAction requires={["client", "write"]} icon={<Plus size={14} />} label="New Onboarding"
                    disabled={actionInFlight} onClick={() => handleCreateWorkflow()} />
                </EmptyStateActions>
              }
            />
          </Card>
        ) : (
          workflows.map((wf) => {
            const tasks = wf.tasks ?? [];
            const done = tasks.filter((t) => t.status === "done" || t.status === "skipped").length;
            const pct = tasks.length > 0 ? Math.round((done / tasks.length) * 100) : 0;
            return (
              <Card key={wf.id} className="bg-white border border-ps-border mb-3">
                <CardContent className="p-5">
                  <div className="flex items-center justify-between mb-3">
                    <div className="flex items-center gap-2">
                      {wf.status === "completed"
                        ? <CheckCircle size={16} className="text-state-ready" />
                        : wf.status === "cancelled"
                        ? <X size={16} className="text-ps-hint" />
                        : <Clock size={16} className="text-state-attention" />}
                      <span className={`text-sm font-medium ${wf.status === "cancelled" ? "text-ps-hint" : "text-ps-ink"}`}>
                        {wf.status === "completed"
                          ? "Onboarding Completed"
                          : wf.status === "cancelled"
                          ? "Onboarding Cancelled"
                          : "Onboarding In Progress"}
                      </span>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-xs text-ps-hint">{done}/{tasks.length} tasks</span>
                      <div className="w-24 h-1.5 bg-ps-border rounded-full overflow-hidden">
                        <div className="h-full bg-state-ready-solid rounded-full" style={{ width: `${pct}%` }} />
                      </div>
                      {mayRun && wf.status === "in_progress" && (
                        <Button variant="plain" size="none" spinner={false}
                          onClick={() => handleCancelWorkflow(wf.id)}
                          disabled={actionInFlight}
                          className="text-3xs text-state-problem hover:underline disabled:opacity-50 shrink-0"
                        >
                          {cancellingWorkflowId === wf.id ? "Cancelling…" : "Cancel"}
                        </Button>
                      )}
                    </div>
                  </div>
                  {tasks.length > 0 && (
                    <div className="space-y-1.5 mt-3">
                      {tasks
                        .sort((a, b) => a.sort_order - b.sort_order)
                        .map((task) => (
                          <div key={task.id} className="flex items-center justify-between px-3 py-2 rounded-md bg-ps-bg">
                            <span className={`text-xs ${task.status === "done" || task.status === "skipped" ? "text-ps-hint line-through" : "text-ps-body"}`}>
                              {task.task_name}
                            </span>
                            {mayRun && task.status !== "done" && task.status !== "skipped" ? (
                              <Button variant="plain" size="none" spinner={false}
                                onClick={() => handleUpdateTask(wf.id, task.id, "done")}
                                className="text-3xs text-brand hover:text-ps-ink ml-2 shrink-0"
                              >
                                Mark Done
                              </Button>
                            ) : (
                              <Badge className={`text-3xs ${TASK_STATUS_COLORS[task.status] ?? "bg-ps-muted text-ps-label"}`}>
                                {statusWords(task.status)}
                              </Badge>
                            )}
                          </div>
                        ))}
                    </div>
                  )}
                  <p className="text-2xs text-ps-hint mt-3">Started {formatDate(wf.created_at)}</p>
                </CardContent>
              </Card>
            );
          })
        )}
      </div>

      {/* Renewals */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-semibold text-brand">
            Renewals
            <span className="ml-2 text-xs text-ps-hint font-normal">({renewals.length})</span>
          </h2>
          {mayRun && (
            <button
              onClick={() => { renewalRefusal.clear(); setRenewalModal(true); }}
              className="flex items-center gap-1 text-xs text-brand border border-brand px-2.5 py-1 rounded hover:bg-brand-light/20"
            >
              <Plus size={12} /> Add Renewal
            </button>
          )}
        </div>
        <Card className="bg-white border border-ps-border">
          <CardContent className="p-0">
            {renewals.length === 0 ? (
              <div className="py-10 text-center">
                <p className="text-sm text-ps-hint">No renewals tracked</p>
              </div>
            ) : (
              <div className="ps-table-scroll">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                      <th className="px-5 py-3 text-left font-medium">Service</th>
                      <th className="px-3 py-3 text-left font-medium">FY</th>
                      <th className="px-3 py-3 text-left font-medium">Renewal Date</th>
                      <th className="px-3 py-3 text-left font-medium">Value</th>
                      <th className="px-3 py-3 text-left font-medium">Status</th>
                      <th className="px-3 py-3"><span className="sr-only">What became of it</span></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {renewals.map((r) => (
                      <tr key={r.id} className="hover:bg-ps-bg">
                        <td className="px-5 py-3 text-ps-ink text-xs font-medium">{r.service_type ?? "—"}</td>
                        <td className="px-3 py-3 text-ps-hint text-xs">{r.financial_year}</td>
                        <td className="px-3 py-3 text-ps-hint text-xs">{formatDate(r.renewal_date)}</td>
                        <td className="px-3 py-3 text-ps-body text-xs">{paiseToCurrency(r.fee_paise ?? 0)}</td>
                        <td className="px-3 py-3">
                          <Badge className={`text-3xs ${RENEWAL_STATUS_COLORS[r.status] ?? "bg-ps-muted text-ps-label"}`}>
                            {statusWords(r.status)}
                          </Badge>
                        </td>
                        <td className="px-3 py-3 text-right">
                          {mayRun && (r.status === "pending" || r.status === "sent") && (
                            <span className="inline-flex gap-2">
                              {r.status === "pending" && <Button size="sm" variant="outline" disabled={actionInFlight} onClick={() => renewalIs(r, "sent")}>Sent to the client</Button>}
                              <Button size="sm" variant="outline" disabled={actionInFlight} onClick={() => renewalIs(r, "accepted")}>Accepted</Button>
                              <Button size="sm" variant="outline" disabled={actionInFlight} onClick={() => renewalIs(r, "rejected")}>Declined</Button>
                            </span>
                          )}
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

      {/* Renewal Modal */}
      {renewalModal && (
        // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and its
        // Cancel are held while its own request is out.
        <Modal title="Add Renewal" maxWidthClass="max-w-md" onClose={() => { if (!actionInFlight) setRenewalModal(false); }}
          footer={<>
            <button disabled={actionInFlight} onClick={() => setRenewalModal(false)} className="flex-1 text-sm text-ps-label border border-ps-border py-2 rounded-md hover:bg-ps-bg disabled:opacity-50">Cancel</button>
            <Button variant="plain" size="none" spinner={false}
              onClick={handleSaveRenewal}
              disabled={actionInFlight || !renewalForm.service_type || !renewalForm.financial_year}
              className="flex-1 text-sm bg-gold text-brand-dark py-2 rounded-md hover:bg-gold-hover disabled:opacity-50"
            >
              {savingRenewal ? "Saving…" : "Save"}
            </Button>
          </>}>
        <div className="space-y-3">
          <div>
            <label className="text-xs text-ps-label">Service Type *</label>
            <Input aria-label="Service Type"
              value={renewalForm.service_type}
              onChange={(e) => setRenewalForm({ ...renewalForm, service_type: e.target.value })}
              className="mt-1 border-ps-border-strong"
              placeholder="e.g. GST Filing, ITR, Audit"
            />
          </div>
          <div>
            <label className="text-xs text-ps-label">Financial Year *</label>
            <Input aria-label="Financial Year"
              value={renewalForm.financial_year}
              onChange={(e) => setRenewalForm({ ...renewalForm, financial_year: e.target.value })}
              className="mt-1 border-ps-border-strong"
              placeholder="e.g. 2025-26"
            />
          </div>
          <div>
            <label className="text-xs text-ps-label">Renewal Date</label>
            <DateInput
              aria-label="Renewal date"
              value={renewalForm.renewal_date}
              financialYear={renewalForm.financial_year || undefined}
              onChange={(v) => setRenewalForm({ ...renewalForm, renewal_date: v })}
              onStateChange={renewalDates.watch("renewal", "Renewal date")}
              className="mt-1 border-ps-border-strong"
            />
          </div>
          <div>
            <label className="text-xs text-ps-label">Value (₹)</label>
            <Input aria-label="Value (₹)"
              type="text"
              inputMode="decimal"
              value={renewalForm.value_paise}
              onChange={(e) => setRenewalForm({ ...renewalForm, value_paise: e.target.value })}
              className="mt-1 border-ps-border-strong"
              placeholder="e.g. 15000"
            />
          </div>
        </div>
        {renewalRefusal.shown && (
          <p role="alert" className="mt-3 text-xs text-state-problem">{renewalRefusal.shown}</p>
        )}
        </Modal>
      )}
    </div>
  );
}
