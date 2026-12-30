"use client";
import { FigureTile } from "@/components/ui/figure-tile";

import React, { useEffect, useState, useCallback } from "react";
import {
  CheckCircle2, XCircle, Clock, AlertTriangle,
  Building2, RefreshCw,
} from "lucide-react";
import { api } from "@/lib/api";
import { ListWindowNotice } from "@/components/lists/ListWindowNotice";
import { readWindow } from "@/lib/lists/readWindow";
import { windowDescription } from "@/lib/lists/window";
import { formatDateTime } from "@/lib/dates/format";
import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { SectionPlaceholder } from "@/components/ui/page-frame";
import { PreparedByAi, type Prepared, type Words } from "@/components/workflows/PreparedByAi";

interface Approval {
  id: string;
  instance_id: string;
  firm_id: string;
  step_name?: string;
  approver_role: string;
  status: string;
  title: string;
  description?: string;
  context_data: Record<string, unknown>;
  due_at?: string;
  escalation_at?: string;
  escalated_to?: string;
  responded_at?: string;
  response_notes?: string;
  created_at: string;
  template_name?: string;
  client_name?: string;
  client_id?: string;
  /** What the AI prepared for this approval, whom a message would go to, and why this person cannot answer it (POST-A-051). */
  prepared?: Prepared | null;
  goes_to?: { emails: string[]; why_nobody: string | null } | null;
  refused?: string | null;
}

/** A drafted message as it stands: the AI's words until somebody changes them. */
const draftedWords = (a: Approval): Words => ({ subject: a.prepared?.subject ?? "", message: a.prepared?.message ?? "" });

function isOverdue(due?: string) {
  if (!due) return false;
  return new Date(due).getTime() < Date.now();                // an instant against an instant: no calendar is read
}

// The window the screen asks for. The server caps this endpoint (routers/workflow_builder.py list_approvals) and answers
// `has_more` and its own ceiling, so the screen never compares a row count to this number (POST-A-262).
const APPROVALS_FETCH_LIMIT = 200;

export default function ApprovalsPage() {
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [win, setWin] = useState<{ hasMore: boolean; limit: number; maxLimit: number } | null>(null);
  const [status, setStatus] = useState("pending");
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no pending approvals" — a masked
  // failure previously rendered "No approvals" with a green checkmark, a
  // false "all caught up" signal on a compliance-approval queue.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [responding, setResponding] = useState<string | null>(null);
  const [respondError, setRespondError] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [words, setWords] = useState<Record<string, Words>>({});
  const [outcome, setOutcome] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params: Record<string, string> = { limit: String(APPROVALS_FETCH_LIMIT) };
      if (status !== "all") params.status = status;
      const res = (await api.workflowEngine.listApprovals(params)) as { success?: boolean; data: unknown; error?: string };
      // A refusal or a payload that is not a list is said, and never drawn as "no approvals".
      const w = res.success === false ? null : readWindow<Approval>(res.data, "approvals", APPROVALS_FETCH_LIMIT);
      if (!w) throw new Error(res.error ?? "Couldn't load approvals. Please try again.");
      setApprovals(w.rows);
      setWin({ hasMore: w.hasMore, limit: w.limit, maxLimit: w.maxLimit });
      setLoadError(null);
    } catch (e) {
      setApprovals([]);
      setWin(null);
      setLoadError(e instanceof Error ? e.message : "Couldn't load approvals. Please try again.");
    } finally {
      setLoading(false);
    }
  }, [status]);

  useEffect(() => { load(); }, [load]);

  const respond = async (id: string, decision: "approved" | "rejected") => {
    setResponding(id);
    setRespondError(null);
    setOutcome(null);
    try {
      const res = (await api.workflowEngine.respondApproval(id, { decision, response_notes: notes[id] || undefined, ...(decision === "approved" ? words[id] : undefined) })) as
        { success?: boolean; error?: string; data?: { outcome?: string | null } };
      if (res.success === false) throw new Error(res.error ?? "Couldn't record your response. Please try again.");
      setOutcome(res.data?.outcome ?? null);
      await load();
    } catch (e) {
      setRespondError(e instanceof Error ? e.message : "Couldn't record your response. Please try again.");
    } finally {
      setResponding(null);
    }
  };

  const pendingCount = approvals.filter((a: Approval) => a.status === "pending").length;
  const overdueCount = approvals.filter((a: Approval) => a.status === "pending" && isOverdue(a.due_at)).length;

  return (
    <div className="min-h-screen bg-ps-bg">
      {/* Header */}
      <div className="bg-white border-b border-ps-border px-4 sm:px-6 py-4">
        <PageHeader
          back={{ href: "/workflows", label: "Workflows" }}
          title="Workflow Approvals"
          subtitle="Review and respond to pending workflow approval requests"
          meta={
            pendingCount > 0 ? (
              <span className="bg-state-attention text-white text-xs font-bold px-2 py-0.5 rounded-full">
                {pendingCount}
              </span>
            ) : undefined
          }
        />
      </div>

      <div className="px-4 sm:px-6 py-6 max-w-4xl mx-auto space-y-6">

        {/* Summary cards */}
        <div className="grid grid-cols-3 gap-4">
          <FigureTile label="Pending" value={`${pendingCount}${win?.hasMore ? "+" : ""}`} tone="attention" />
          <FigureTile label="Overdue" value={`${overdueCount}${win?.hasMore ? "+" : ""}`} tone="problem" />
          <FigureTile label="All Today" value={`${approvals.length}${win?.hasMore ? "+" : ""}`} tone="brand" />
        </div>

        {/* Filter */}
        <div className="flex items-center gap-3">
          <select
            aria-label="Filter approvals by status"
            value={status}
            onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setStatus(e.target.value)}
            className="px-3 py-2 text-sm border border-ps-border rounded-lg bg-white"
          >
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="escalated">Escalated</option>
            <option value="all">All</option>
          </select>
          <button onClick={load} className="flex items-center gap-1.5 text-sm text-ps-label hover:text-brand">
            <RefreshCw size={14} /> Refresh
          </button>
        </div>

        {respondError && (
          <div role="alert" className="flex items-center justify-between gap-2 bg-state-problem-surface border border-state-problem-border rounded-lg px-4 py-2.5">
            <p className="text-xs text-state-problem">{respondError}</p>
            <button onClick={() => setRespondError(null)} className="text-xs text-state-problem hover:underline shrink-0">Dismiss</button>
          </div>
        )}

        {outcome && (
          <p role="status" className="rounded-lg border border-ps-border bg-white px-4 py-2.5 text-sm text-ps-body">{outcome}</p>
        )}

        {win && !loading && !loadError && (
          <ListWindowNotice
            hasMore={win.hasMore}
            what={windowDescription(approvals.length, "approvals", "latest")}
            limit={win.limit}
            maxLimit={win.maxLimit}
            elsewhere={status === "pending"
              ? "Respond to these and the next ones will appear."
              : "Pick a status to narrow the list."}
          />
        )}

        {/* Approvals list */}
        {loading ? (
          <SectionPlaceholder label="Loading approvals" shape="list" rows={4} />
        ) : loadError ? (
          <div className="text-center py-16">
            <AlertTriangle size={40} className="mx-auto text-state-problem mb-3" />
            <p className="text-sm text-state-problem font-medium">{loadError}</p>
            <button onClick={() => load()} className="mt-3 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">Retry</button>
          </div>
        ) : approvals.length === 0 ? (
          <div className="text-center py-16">
            <CheckCircle2 size={40} className="mx-auto text-state-ready mb-3" />
            <p className="text-ps-label">No {status === "all" ? "" : status} approvals</p>
          </div>
        ) : (
          <div className="space-y-4">
            {approvals.map((approval: Approval) => {
              const overdue = approval.status === "pending" && isOverdue(approval.due_at);
              return (
                <div
                  key={approval.id}
                  className={`bg-white border rounded-xl p-5 ${
                    overdue ? "border-state-problem-border bg-state-problem-surface/30" : "border-ps-border"
                  }`}
                >
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap mb-1">
                        {overdue && (
                          <span className="flex items-center gap-1 text-xs bg-state-problem-surface text-state-problem px-2 py-0.5 rounded-full font-medium">
                            <AlertTriangle size={10} /> Overdue
                          </span>
                        )}
                        <span className="text-xs bg-brand-surface text-brand px-2 py-0.5 rounded-full font-medium">
                          {approval.approver_role}
                        </span>
                        {approval.template_name && (
                          <span className="text-xs text-ps-hint">via {approval.template_name}</span>
                        )}
                      </div>

                      <h3 className="font-semibold text-brand text-sm">{approval.title}</h3>
                      {approval.description && (
                        <p className="text-xs text-ps-label mt-1">{approval.description}</p>
                      )}

                      {approval.prepared && (
                        <PreparedByAi prepared={approval.prepared} goesTo={approval.goes_to}
                          {...(approval.status === "pending" && !approval.refused
                            ? { words: words[approval.id] ?? draftedWords(approval), onWords: (w: Words) => setWords((prev) => ({ ...prev, [approval.id]: w })) } : {})} />
                      )}

                      {typeof approval.context_data?.client_name === "string" && (
                        <div className="flex items-center gap-1 mt-2 text-xs text-ps-label">
                          <Building2 size={11} />
                          <span>{approval.context_data.client_name}</span>
                        </div>
                      )}

                      <div className="flex items-center gap-4 mt-2 text-xs text-ps-hint">
                        <span className="flex items-center gap-1">
                          <Clock size={10} />
                          Due: <strong className={overdue ? "text-state-problem" : "text-ps-label"}>{formatDateTime(approval.due_at)}</strong>
                        </span>
                        <span>Created: {formatDateTime(approval.created_at)}</span>
                      </div>
                    </div>

                    {/* Status badge */}
                    <div className="flex-shrink-0">
                      {approval.status === "approved" && (
                        <span className="flex items-center gap-1 text-xs bg-state-ready-surface text-state-ready px-3 py-1.5 rounded-lg font-medium">
                          <CheckCircle2 size={12} /> Approved
                        </span>
                      )}
                      {approval.status === "rejected" && (
                        <span className="flex items-center gap-1 text-xs bg-state-problem-surface text-state-problem px-3 py-1.5 rounded-lg font-medium">
                          <XCircle size={12} /> Rejected
                        </span>
                      )}
                      {approval.status === "escalated" && (
                        <span className="flex items-center gap-1 text-xs bg-state-attention-surface text-state-attention px-3 py-1.5 rounded-lg font-medium">
                          <AlertTriangle size={12} /> Escalated
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Response section for pending */}
                  {approval.status === "pending" && approval.refused && (
                    <p className="mt-4 pt-4 border-t border-ps-border text-xs text-ps-label">{approval.refused}</p>
                  )}
                  {approval.status === "pending" && !approval.refused && (
                    <div className="mt-4 pt-4 border-t border-ps-border">
                      <textarea aria-label="Notes on your decision (optional)"
                        placeholder="Optional notes..."
                        value={notes[approval.id] || ""}
                        onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => setNotes((prev: Record<string, string>) => ({ ...prev, [approval.id]: e.target.value }))}
                        rows={2}
                        className="w-full px-3 py-2 text-xs border border-ps-border rounded-lg resize-none focus:outline-none focus:ring-2 focus:ring-brand/20 mb-3"
                      />
                      <div className="flex items-center gap-2">
                        <Button variant="plain" size="none"
                          onClick={() => respond(approval.id, "approved")}
                          disabled={responding === approval.id}
                          className="flex items-center gap-1.5 px-4 py-2 text-xs font-semibold rounded-lg bg-state-ready text-white hover:bg-state-ready/90 disabled:opacity-50"
                        >
                          <CheckCircle2 size={12} />
                          {responding === approval.id ? "Processing..." : "Approve"}
                        </Button>
                        <Button variant="plain" size="none"
                          onClick={() => respond(approval.id, "rejected")}
                          disabled={responding === approval.id}
                          className="flex items-center gap-1.5 px-4 py-2 text-xs font-semibold rounded-lg bg-state-problem-surface text-state-problem border border-state-problem-border hover:bg-state-problem-hover disabled:opacity-50"
                        >
                          <XCircle size={12} />
                          Reject
                        </Button>
                      </div>
                    </div>
                  )}

                  {/* Show response for completed */}
                  {approval.status !== "pending" && approval.response_notes && (
                    <div className="mt-3 pt-3 border-t border-ps-border text-xs text-ps-label">
                      <strong>Notes:</strong> {approval.response_notes}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
