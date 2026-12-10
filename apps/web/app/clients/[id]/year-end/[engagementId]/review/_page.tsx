"use client";

import { useEffect, useState, useCallback } from "react";
import { CheckCircle2, Circle, User, Loader2 } from "lucide-react";
import { yearEndApi, type ReviewStep, type ReviewHistory, type ReviewStatus } from "@/lib/api/yearEnd";
import { Skeleton, FormSkeleton, TimelineSkeleton, LoadingRegion } from "@/components/ui/skeleton";
import { useEngagementId } from "../_engagementId";
import { useRefreshEngagement } from "../_engagementRefresh";
import { formatDate } from "@/lib/dates/format";
import { Can } from "@/components/Can";

function timeAgo(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return formatDate(iso);
}

const STEP_LABELS: Record<string, string> = {
  prepared: "Prepared",
  reviewed: "Reviewed",
  approved: "Approved / Locked",
};

const ACTION_BADGE: Record<string, string> = {
  submitted: "bg-state-attention-surface text-state-attention",
  approved: "bg-state-ready-surface text-state-ready",
  revision_requested: "bg-state-problem-surface text-state-problem",
  final_approved: "bg-state-ready-surface text-state-ready",
  locked: "bg-state-done-surface text-state-done",
};

interface ReviewData {
  steps: ReviewStep[];
  history: ReviewHistory[];
}

export default function ReviewPage() {
  // window.location, not useParams(): on the deployed static export every
  // dynamic segment is "_placeholder" (see ../_engagementId.ts).
  const engagementId = useEngagementId();
  // Every action below flips the engagement's own status (draft -> in_review,
  // in_review -> approved, approved -> locked, locked -> draft on Reopen).
  // This tab's own state already reflects that on success; the workspace
  // header's status chip does not unless it is told to re-fetch.
  const refreshEngagement = useRefreshEngagement();

  const [reviewData, setReviewData] = useState<ReviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [comment, setComment] = useState("");
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<{ msg: string; ok: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await yearEndApi.review.get(engagementId);
      if (!res.success) throw new Error(res.error ?? "Failed to load review");
      setReviewData(res.data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [engagementId]);

  useEffect(() => { load(); }, [load]);

  async function doAction(action: "submit" | "approve" | "requestRevision" | "finalApprove" | "reopen") {
    setActionLoading(action);
    setActionMsg(null);
    try {
      const c = comment.trim() || undefined;
      // Reopening is the one action whose reason is not optional — it reverses
      // a Partner's final approval and lets postings back into a closed year,
      // and the audit row is what answers for that at the next review. Caught
      // here so the CA is told before the round trip; the backend refuses it
      // too, which is where the rule actually lives.
      if (action === "reopen" && !c) {
        setActionMsg({ msg: "Give a reason for reopening — it goes on the audit trail.", ok: false });
        setActionLoading(null);
        return;
      }
      let res;
      if (action === "submit") res = await yearEndApi.review.submitForReview(engagementId, c);
      else if (action === "approve") res = await yearEndApi.review.approve(engagementId, c);
      else if (action === "requestRevision") res = await yearEndApi.review.requestRevision(engagementId, c);
      else if (action === "reopen") res = await yearEndApi.review.reopen(engagementId, c as string);
      else res = await yearEndApi.review.finalApprove(engagementId, c);
      if (!res.success) throw new Error(res.error ?? "Action failed");
      setComment("");
      setActionMsg({ msg: "Action completed successfully.", ok: true });
      await load();
      refreshEngagement();
    } catch (err) {
      setActionMsg({ msg: err instanceof Error ? err.message : "Action failed", ok: false });
    } finally {
      setActionLoading(null);
    }
  }

  if (loading) {
    return (
      <LoadingRegion label="Loading the review" className="p-4 sm:p-6 space-y-5 max-w-2xl mx-auto">
        {/* Three-step timeline placeholder */}
        <div className="bg-white rounded-xl border border-ps-border p-5 shadow-sm">
          <Skeleton className="h-3 w-32 mb-4" />
          <div className="flex items-start gap-4">
            {Array.from({ length: 3 }).map((_, i) => (
              <div key={i} className="flex-1 flex flex-col items-center gap-2">
                <Skeleton className="h-8 w-8 rounded-full" />
                <Skeleton className="h-2.5 w-16" />
              </div>
            ))}
          </div>
        </div>
        {/* Action panel placeholder */}
        <FormSkeleton fields={1} className="bg-white rounded-xl border border-ps-border p-5" />
        {/* Review history placeholder */}
        <TimelineSkeleton rows={3} className="bg-white rounded-xl border border-ps-border p-5" />
      </LoadingRegion>
    );
  }

  if (error) {
    return (
      <div className="p-4 sm:p-6">
        <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-4 text-sm text-state-problem">
          {error}
          <button onClick={load} className="ml-3 underline text-xs">Retry</button>
        </div>
      </div>
    );
  }

  if (!reviewData) return null;

  const { steps, history } = reviewData;

  // Determine current status from history
  const latestHistory = history[0];
  const currentStatus: ReviewStatus = (latestHistory?.to_status ?? "draft") as ReviewStatus;

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-2xl mx-auto">

      {/* Three-step timeline */}
      <div className="bg-white rounded-xl border border-ps-border p-5 shadow-sm">
        <p className="text-xs font-semibold text-ps-body mb-4">Review Timeline</p>
        <div className="flex items-start gap-0 relative">
          {(["prepared", "reviewed", "approved"] as const).map((stepKey, idx) => {
            const step = steps.find((s) => s.step === stepKey);
            const done = !!step?.completed_at;
            return (
              <div key={stepKey} className="flex-1 flex flex-col items-center relative">
                {/* Connector line */}
                {idx < 2 && (
                  <div className={`absolute top-4 left-1/2 w-full h-0.5 ${done ? "bg-state-ready-solid" : "bg-ps-border"}`} />
                )}
                {/* Icon */}
                <div className={`w-8 h-8 rounded-full flex items-center justify-center z-10 border-2 ${
                  done
                    ? "bg-state-ready-surface border-state-ready-solid"
                    : "bg-white border-ps-border"
                }`}>
                  {done ? (
                    <CheckCircle2 size={14} className="text-state-ready" />
                  ) : (
                    <Circle size={14} className="text-ps-disabled" />
                  )}
                </div>
                {/* Label */}
                <div className="mt-2 text-center px-1">
                  <p className="text-3xs font-semibold text-ps-body">{STEP_LABELS[stepKey]}</p>
                  {done && step ? (
                    <>
                      <p className="text-3xs text-ps-label mt-0.5">{step.user_name ?? "—"}</p>
                      {step.user_role && <p className="text-3xs text-ps-hint">{step.user_role}</p>}
                      {step.completed_at && (
                        <p className="text-3xs text-ps-hint">{timeAgo(step.completed_at)}</p>
                      )}
                      {step.comment && (
                        <p className="text-3xs text-ps-label mt-1 italic max-w-[100px] mx-auto truncate" title={step.comment}>
                          &quot;{step.comment}&quot;
                        </p>
                      )}
                    </>
                  ) : (
                    <p className="text-3xs text-ps-disabled mt-0.5">Pending</p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Action panel */}
      <div className="bg-white rounded-xl border border-ps-border p-5 space-y-3 shadow-sm">
        <p className="text-xs font-semibold text-ps-body">Your Action</p>

        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Comment (optional)</label>
          <textarea aria-label="Comment (optional)"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            rows={3}
            placeholder="Add a comment for the reviewer…"
            className="w-full text-xs px-3 py-2 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand resize-none"
          />
        </div>

        {actionMsg && (
          <div className={`rounded-lg px-4 py-2 text-xs font-medium ${actionMsg.ok ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
            {actionMsg.msg}
          </div>
        )}

        <div className="flex flex-wrap gap-2">
          {/* Submit for Review — available in draft */}
          {currentStatus === "draft" && (
            <ActionButton
              label="Submit for Review"
              action={() => doAction("submit")}
              loading={actionLoading === "submit"}
              variant="primary"
            />
          )}

          {/* Approve — available in_review. Approve and Request Revision ask `year_end` `approve` (Manager and above), and were
              offered to an Executive, who was refused (POST-A-455). */}
          {currentStatus === "in_review" && (
            <Can resource="year_end" action="approve" fallback={
              <p className="text-xs text-ps-label py-2">Approving this review or sending it back for revision needs permission to approve year-end work, so those buttons are not shown to you.</p>
            }>
              <ActionButton
                label="Approve"
                action={() => doAction("approve")}
                loading={actionLoading === "approve"}
                variant="success"
              />
              <ActionButton
                label="Request Revision"
                action={() => doAction("requestRevision")}
                loading={actionLoading === "requestRevision"}
                variant="danger"
              />
            </Can>
          )}

          {/* Final Approve & Lock — available in approved. It asks `year_end` `final_approve` (Partner only), and was offered to a
              Manager and an Executive (POST-A-455). */}
          {currentStatus === "approved" && (
            <Can resource="year_end" action="final_approve" fallback={
              <p className="text-xs text-ps-label py-2">The final approval, which locks the year, needs permission to give it, so the button is not shown to you.</p>
            }>
              <ActionButton
                label="Final Approve & Lock"
                action={() => doAction("finalApprove")}
                loading={actionLoading === "finalApprove"}
                variant="primary"
              />
            </Can>
          )}

          {/* Reopen — the only action available on a locked engagement (ACC-05).
              A closed year is reopened at least once a season in every Indian
              practice: a revised bank interest certificate in October, a
              §143(1) intimation, an audit adjustment found while filing the
              ITR. Partner-only, and the backend refuses without a reason. */}
          {currentStatus === "locked" && (
            <>
              <p className="text-xs text-ps-label py-2">
                This engagement is locked and the client&apos;s financial year is closed
                for posting. A Partner can reopen it — give the reason above; it goes
                on the audit trail.
              </p>
              <Can resource="year_end" action="final_approve">
                <ActionButton
                  label="Reopen Year"
                  action={() => doAction("reopen")}
                  loading={actionLoading === "reopen"}
                  variant="danger"
                />
              </Can>
            </>
          )}
        </div>
      </div>

      {/* Review history */}
      {history.length > 0 && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-4 py-3 border-b border-ps-border">
            <p className="text-xs font-semibold text-ps-body">Review History</p>
          </div>
          <div className="divide-y divide-ps-border">
            {history.map((h) => (
              <div key={h.id} className="px-4 py-3 flex items-start gap-3">
                <div className="w-6 h-6 rounded-full bg-ps-muted flex items-center justify-center flex-shrink-0 mt-0.5">
                  <User size={10} className="text-ps-label" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <p className="text-xs font-medium text-ps-body">{h.performed_by}</p>
                    <span className={`text-3xs font-medium px-1.5 py-0.5 rounded-full ${ACTION_BADGE[h.action] ?? "bg-ps-muted text-ps-label"}`}>
                      {h.action.replace(/_/g, " ")}
                    </span>
                    <span className="text-3xs text-ps-hint">{timeAgo(h.performed_at)}</span>
                  </div>
                  {h.comment && (
                    <p className="text-3xs text-ps-label mt-0.5 italic">&quot;{h.comment}&quot;</p>
                  )}
                  {h.from_status && (
                    <p className="text-3xs text-ps-disabled mt-0.5">
                      {h.from_status} → {h.to_status}
                    </p>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function ActionButton({
  label,
  action,
  loading,
  variant,
}: {
  label: string;
  action: () => void;
  loading: boolean;
  variant: "primary" | "success" | "danger";
}) {
  const styles = {
    primary: "bg-gold text-brand-dark hover:bg-gold-hover",
    success: "bg-state-ready text-white hover:bg-state-ready/90",
    danger: "bg-state-problem-surface text-state-problem hover:bg-state-problem-hover border border-state-problem-border",
  };

  return (
    <button
      onClick={action}
      disabled={loading}
      className={`flex items-center gap-1.5 text-xs px-3 py-2 rounded-lg disabled:opacity-50 ${styles[variant]}`}
    >
      {loading && <Loader2 size={11} className="animate-spin" />}
      {label}
    </button>
  );
}
