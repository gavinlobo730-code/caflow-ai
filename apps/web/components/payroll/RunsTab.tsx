"use client";

/**
 * The Register tab of a client's Payroll (POST-A-133): the month's run, its slips, and finalising, recomputing or deleting it. Loaded when opened.
 */
import { useCallback, useEffect, useState } from "react";
import { CheckCircle, Download, Play, RefreshCw, Users } from "lucide-react";
import { api } from "@/lib/api";
import { OtherDeductions } from "@/components/payroll/OtherDeductions";
import { usePermissions } from "@/lib/auth/AuthContext";
import { LoadingRegion, Skeleton, TableSkeleton, TransactionListSkeleton } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { formatMonthYear } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { failureSentence } from "@/lib/api/failureSentence";
import { istToday } from "@/lib/dateMath";
import { gapsNamedBy } from "@/lib/payroll/runGaps";
import type { RunGaps } from "@/lib/payroll/runGaps";
import type { PayrollRun, Slip } from "@/components/payroll/payrollShared";
import {
  CREATE_FAILED, DELETE_FAILED, FINALIZE_FAILED, OVERRIDE_REASON_MIN, RECOMPUTE_FAILED, StatusBadge, apiFetch,
  fmt, refusalText,
} from "@/components/payroll/payrollShared";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

// ─── Payroll Runs Tab ─────────────────────────────────────────────────────────

export function RunsTab({ clientId, firmId, openDoc }:
    { clientId: string; firmId: string;
      /** ACC-22 — the payroll run a ledger drill-through arrived at. */
      openDoc?: string | null }) {
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [selectedRun, setSelectedRun] = useState<string | null>(null);
  const [slips, setSlips] = useState<Slip[]>([]);
  const [loadingSlips, setLoadingSlips] = useState(false);
  const [finalizing, setFinalizing] = useState<string | null>(null);
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayFinalize = canDo("payroll", "finalize");                  // closed while the permissions are read
  // M17: a failed runs/slips fetch must not render as "No payroll runs yet" /
  // an empty slip table — both look identical to genuinely having no data.
  const [loadFailed, setLoadFailed] = useState(false);
  const [slipsFailed, setSlipsFailed] = useState(false);
  // One payslip as a PDF, for the CA. The staff route
  // GET /api/payroll/salary-slips/{id}/pdf used to be called only by the
  // EMPLOYEE portal, which could never pass it (payroll-01), so once that
  // button moved to the employee's own door this table is where staff reach it.
  const [slipPdfBusy, setSlipPdfBusy] = useState<string | null>(null);
  const [slipPdfError, setSlipPdfError] = useState<string | null>(null);
  async function downloadSlipPdf(slipId: string) {
    setSlipPdfBusy(slipId);
    setSlipPdfError(null);
    try {
      await api.payroll.downloadPayslip(slipId);
    } catch (e) {
      setSlipPdfError(e instanceof Error ? e.message : "Could not download the payslip.");
    } finally {
      setSlipPdfBusy(null);
    }
  }
  const [createError, setCreateError] = useState<string | null>(null);
  /** Sentences the server composed about what this run could NOT establish —
   *  attendance nobody entered, a state PT slab we do not model. Rendered
   *  verbatim; see createRun. */
  const [runGaps, setRunGaps] = useState<string[]>([]);
  const [finalizeError, setFinalizeError] = useState<string | null>(null);
  // PAY-21. A run computed before the attendance was entered, or against the
  // wrong client, could not be fixed at all: creating the month again 409s,
  // there was no delete, and reversing a finalised run reopened it with the
  // SAME slips. Both actions are the server's and are refused there on anything
  // released; these two flags only stop a double click.
  const [rebuilding, setRebuilding] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  /** The run whose finalise was refused, and what stood. Null when nothing is
   *  blocked — a separate state from finalizeError because a block is not a
   *  failure and is answered differently. */
  const [blockedRun, setBlockedRun] = useState<
    { runId: string; gaps: string[]; message: string } | null>(null);
  const [overrideReason, setOverrideReason] = useState("");

  // No filing walk-through is offered for the PF return or the ESI payment: no software can file either, so the owner retired
  // them on 16-12-2026 (POST-A-476). The CA files on EPFO's and ESIC's portals and records it here.

  const now = istToday();
  const defaultMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const [month, setMonth] = useState(defaultMonth);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await apiFetch<PayrollRun[]>(`/api/payroll/runs?client_id=${clientId}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); return; }
      setRuns(res.data || []);
    } catch {
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function createRun() {
    setCreating(true);
    setCreateError(null);
    setRunGaps([]);
    let thrown = null as unknown;
    const res = await apiFetch("/api/payroll/runs", { method: "POST", body: JSON.stringify({ client_id: clientId, firm_id: firmId, month }) })
      .catch((e: unknown) => { thrown = e; return null; }) as {
        success?: boolean; error?: string | null; data?: RunGaps } | null;
    setCreating(false);
    // task #229: previously discarded — a duplicate-run 409 or RBAC/guardrail
    // rejection produced silent no-op with zero explanation of why nothing
    // happened.
    if (!res || res.success === false) {
      // a request that got no answer says that it is not known whether the run was made, and not that it failed (POST-A-410)
      setCreateError(thrown ? failureSentence(thrown, CREATE_FAILED, "write") : refusalText(res) ?? CREATE_FAILED);
      return;
    }
    // Shown and never dropped: a gap that stays in the answer is a deduction left out with nobody told.
    setRunGaps(gapsNamedBy(res));
    await load();
  }

  /** Finalize, and handle the block.
   *
   *  Migration 328: a run with an unresolved statutory or attendance gap is
   *  REFUSED, because finalising posts a real, immutable general-ledger
   *  journal — the gaps stopped being advice at exactly that moment. The
   *  server names them; a Partner may go ahead with a written reason, which is
   *  recorded on the transition log beside the gaps that stood.
   *
   *  `overrideReason` is passed explicitly rather than read from state so the
   *  retry cannot race the textarea.
   */
  async function finalizeRun(runId: string, overrideReason?: string) {
    setFinalizing(runId);
    setFinalizeError(null);
    let thrown = null as unknown;
    const res = await apiFetch(`/api/payroll/runs/${runId}/finalize`, {
      method: "POST",
      body: JSON.stringify(overrideReason ? { override_reason: overrideReason } : {}),
    }).catch((e: unknown) => { thrown = e; return null; }) as {
      success?: boolean; error?: string | null;
      detail?: string | { message?: string; gaps?: string[] };
      data?: { overridden_gaps?: string[]; loan_writedown_owed?: boolean };
    } | null;
    setFinalizing(null);

    // task #229: finalize posts a real, immutable GL journal — a silently
    // discarded failure (empty run, journal-posting error, already
    // finalized) left the CA with no idea the run was still a draft.
    if (!res || res.success === false) {
      const detail = res?.detail;
      if (detail && typeof detail === "object" && Array.isArray(detail.gaps)) {
        // The block, not a failure. Show what stood and offer the override —
        // and do NOT clear it into a generic error, because the sentences are
        // the whole point of having collected them.
        setBlockedRun({ runId, gaps: detail.gaps, message: detail.message ?? "" });
        setOverrideReason("");
        return;
      }
      // Releasing posts the run's journal: a request that got no answer may have been the one that posted it, and the sentence says that it is not known (POST-A-410)
      setFinalizeError(thrown ? failureSentence(thrown, FINALIZE_FAILED, "write") : (typeof detail === "string" ? detail : null) ?? res?.error ?? FINALIZE_FAILED);
      return;
    }
    // The release stands (its journal is posted) but the loan balances were not all written down. Said here, where the
    // person who pressed Release is looking, and offered again on the Runs tab until it is done.
    if (res.data?.loan_writedown_owed) {
      setFinalizeError("The run was released, but the loan balances could not all be written down. Open the Runs "
        + "tab and press Write loans down to finish it; until then the loans still show the old balances.");
    }
    setBlockedRun(null);
    setOverrideReason("");
    // The note about the run just made says "the run is a draft: nothing is posted or paid". Once a run is released that is no longer so.
    setRunGaps([]);
    await load();
  }

  /** Rebuild a draft run's slips from the master data as it stands now.
   *
   *  The SERVER decides whether it may: a finalised run has posted its journal
   *  and registered its §192 TDS, and the 409 it answers with names the
   *  reversal path instead. Nothing here re-tests the status — a second opinion
   *  about what may be rebuilt is how a screen comes to offer an action the
   *  server refuses. The buttons are hidden on a released run so a CA is not
   *  invited to try, which is a different thing from deciding.
   */
  async function recomputeRun(runId: string) {
    setRebuilding(runId);
    setFinalizeError(null);
    let thrown = null as unknown;
    const res = await apiFetch(`/api/payroll/runs/${runId}/recompute`, { method: "POST" })
      .catch((e: unknown) => { thrown = e; return null; }) as { success?: boolean; error?: string | null; detail?: string; data?: RunGaps } | null;
    setRebuilding(null);
    if (!res || res.success === false) {
      setFinalizeError(thrown ? failureSentence(thrown, RECOMPUTE_FAILED, "write") : (typeof res?.detail === "string" ? res.detail : null) ?? res?.error ?? RECOMPUTE_FAILED);
      return;
    }
    // What the rebuilt run could not establish, which is not what the first one could not.
    setRunGaps(gapsNamedBy(res));
    await load();
  }

  /** Throw a draft run away so the month can be created again. */
  async function deleteRun(runId: string) {
    setRebuilding(runId);
    setFinalizeError(null);
    let thrown = null as unknown;
    const res = await apiFetch(`/api/payroll/runs/${runId}`, { method: "DELETE" })
      .catch((e: unknown) => { thrown = e; return null; }) as { success?: boolean; error?: string | null; detail?: string } | null;
    setRebuilding(null);
    setConfirmDelete(null);
    if (!res || res.success === false) {
      setFinalizeError(thrown ? failureSentence(thrown, DELETE_FAILED, "write") : (typeof res?.detail === "string" ? res.detail : null) ?? res?.error ?? DELETE_FAILED);
      return;
    }
    setRunGaps([]);
    await load();
  }

  async function fetchSlips(runId: string) {
    setLoadingSlips(true);
    setSlipsFailed(false);
    const res = await apiFetch<Slip[]>(`/api/payroll/runs/${runId}/slips`).catch(() => /* no answer: the check just below sets slipsFailed */ null);
    if (!res || (res as { success?: boolean }).success === false) { setSlipsFailed(true); setSlips([]); setLoadingSlips(false); return; }
    setSlips(res.data || []);
    setLoadingSlips(false);
  }

  function loadSlips(runId: string) {
    if (selectedRun === runId) { setSelectedRun(null); return; }
    setSelectedRun(runId);
    fetchSlips(runId);
  }

  const list = useList(slips, {
    employee: (s) => s.payroll_employees?.name,
    gross: (s) => s.gross_paise,
    pf: (s) => s.pf_employee_paise,
    esi: (s) => s.esi_employee_paise,
    pt: (s) => s.pt_paise,
    tds: (s) => s.tds_paise,
    net: (s) => s.net_paise,
  });
  if (loading) return (
    <LoadingRegion label="Loading the payroll runs" className="p-5 space-y-4">
      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <Skeleton className="h-2.5 w-24 mb-3" />
        <div className="flex items-end gap-3">
          <Skeleton className="h-9 w-40 rounded-lg" />
          <Skeleton className="h-9 w-32 rounded-lg" />
        </div>
      </div>
      <TransactionListSkeleton rows={3} />
    </LoadingRegion>
  );

  return (
    <div className="p-5 space-y-4">
      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <p className="text-xs font-semibold text-ps-ink mb-3">Create New Run</p>
        <div className="flex flex-col items-stretch gap-3 sm:flex-row sm:items-end">
          <div>
            <label className="block text-2xs text-ps-label mb-1">Month</label>
            <input aria-label="Month" type="month" value={month} onChange={e => setMonth(e.target.value)}
              className="w-full border border-ps-border rounded-lg px-3 py-1.5 text-sm text-ps-ink outline-none focus:border-brand sm:w-auto" />
          </div>
          <Button variant="plain" size="none" onClick={createRun} disabled={creating}
            className="flex items-center justify-center gap-1.5 px-4 py-1.5 bg-gold text-brand-dark text-xs font-medium rounded-lg hover:bg-gold-hover disabled:opacity-50">
            <Play size={12} /> {creating ? "Computing…" : "Compute & Draft"}
          </Button>
        </div>
        {createError && <Callout tone="problem">{createError}</Callout>}
        {runGaps.length > 0 && (
          <div className="mt-3 rounded border border-state-attention-border bg-state-attention-surface px-3 py-2">
            <p className="text-xs font-medium text-state-attention">
              This run computed, but {runGaps.length} thing{runGaps.length === 1 ? "" : "s"} could not be established:
            </p>
            <ul className="mt-1 space-y-0.5">
              {runGaps.map((g, i) => (
                <li key={i} className="text-2xs text-state-attention">· {g}</li>
              ))}
            </ul>
            <p className="text-2xs text-state-attention mt-1.5">
              The run is a draft: nothing is posted or paid. Fix these and press Recompute on the run,{" "}
              {mayFinalize
                ? "or finalise it if the figures are right."
                : "or, if the figures are right, ask someone who may finalise payroll runs to finalise it."}
            </p>
            {/* PAY-15: this panel NAMED the attendance nobody had entered and
                offered no way to enter it, so the one instruction it gave —
                "fix these" — could not be followed from here. The editor is
                `/payroll/attendance`; there is deliberately no second one on
                this tab, because two editors of one table drift. The link
                carries the client and the month so it opens on this roster and
                not the whole firm's. */}
            {runGaps.some(g => g.toLowerCase().includes("attendance")) && (
              <a
                href={`/payroll/attendance?client=${encodeURIComponent(clientId)}&month=${encodeURIComponent(month)}`}
                className="inline-flex items-center gap-1 mt-2 text-2xs font-medium text-state-attention underline underline-offset-2 hover:text-ps-ink"
              >
                Enter attendance for {month} →
              </a>
            )}
          </div>
        )}
      </div>

      {finalizeError && <Callout tone="problem">{finalizeError}</Callout>}

      {/* The block. Migration 328: finalising posts a journal that cannot be
          changed afterwards, so a run with an unresolved gap is refused rather
          than warned about. The gaps are NAMED — a count would send the CA back
          to the draft to work out which. */}
      {blockedRun && (
        <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3 space-y-2">
          <p className="text-xs font-semibold text-state-attention">
            {blockedRun.message || "This run has things it could not establish."}
          </p>
          <ul className="space-y-0.5">
            {blockedRun.gaps.map((g, i) => (
              <li key={i} className="text-2xs text-state-attention">· {g}</li>
            ))}
          </ul>
          <div>
            <label className="block text-2xs font-medium text-state-attention mb-1">
              Releasing anyway? Say why — this goes on the release log beside these
              items and is what a reviewer reads months later.
            </label>
            <textarea aria-label="Releasing anyway? Say why — this goes on the release log beside these items and is what a reviewer reads months later."
              value={overrideReason}
              onChange={e => setOverrideReason(e.target.value)}
              rows={2}
              placeholder="e.g. Client confirmed by email on the 3rd that nobody was on leave."
              className="w-full border border-state-attention-border rounded-lg px-2.5 py-1.5 text-xs text-ps-ink outline-none focus:border-state-attention bg-white"
            />
            <p className="text-3xs text-state-attention mt-0.5">
              {overrideReason.trim().length}/{OVERRIDE_REASON_MIN} characters
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="plain" size="none"
              onClick={() => finalizeRun(blockedRun.runId, overrideReason.trim())}
              disabled={overrideReason.trim().length < OVERRIDE_REASON_MIN
                        || finalizing === blockedRun.runId}
              className="text-2xs px-3 py-1.5 bg-state-attention text-white rounded-lg hover:bg-state-attention/90 disabled:opacity-40"
            >
              {finalizing === blockedRun.runId ? "Finalising…" : "Finalise anyway"}
            </Button>
            <button
              onClick={() => { setBlockedRun(null); setOverrideReason(""); }}
              className="text-2xs px-3 py-1.5 border border-state-attention-border text-state-attention rounded-lg hover:bg-state-attention-hover"
            >
              Go back and fix them
            </button>
          </div>
        </div>
      )}

      <div className="space-y-2">
        {loadFailed ? (
          <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
            <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load payroll runs — the request failed or timed out.</p>
            <button onClick={() => load()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
          </div>
        ) : (
        <>
        {runs.length === 0 && (
          <div className="bg-white rounded-xl border border-ps-border shadow-sm">
            <EmptyState
              icon={<Play size={28} />}
              className="py-10"
              title="No payroll runs yet"
              description="Pick the month above and press Compute & Draft. A run is worked out from the employees entered under Inputs, so add them first if the list there is empty."
              action={
                <EmptyStateActions>
                  <EmptyStateAction requires={["payroll", "write"]} variant="secondary" icon={<Users size={14} />} label="Go to Inputs"
                    href={`/clients/${clientId}/payroll?tab=inputs`} />
                </EmptyStateActions>
              }
            />
          </div>
        )}
        {runs.map(r => (
          <div key={r.id} className={"bg-white rounded-xl border overflow-hidden " +
              (openDoc && r.id === openDoc
                ? "border-state-attention-border ring-2 ring-state-attention-border" : "border-ps-border")}>
            <div className="flex items-center justify-between px-4 py-3 max-sm:flex-wrap max-sm:gap-2">
              <div className="flex items-center gap-3">
                <StatusBadge status={r.status} />
                <div>
                  <p className="text-sm font-semibold text-ps-ink">{formatMonthYear(r.month)}</p>
                  <p className="text-2xs text-ps-hint">{r.headcount} employees · Gross {fmt(r.total_gross_paise)}</p>
                </div>
              </div>
              <div className="flex items-center gap-2 max-sm:flex-wrap">
                <button onClick={() => loadSlips(r.id)} className="text-2xs text-link hover:text-link-hover px-2 py-1 rounded hover:bg-brand-surface">
                  {selectedRun === r.id ? "Hide Slips" : "View Slips"}
                </button>
                {/* Finalise asks `payroll` `finalize` (Partner only); it was offered to a Manager, who was refused (POST-A-455). */}
                {r.status !== "finalized" && r.status !== "paid" && mayFinalize && (
                  <Button variant="plain" size="none" onClick={() => finalizeRun(r.id)} disabled={finalizing === r.id}
                    className="flex items-center gap-1 text-2xs px-3 py-1.5 bg-state-ready text-white rounded-lg hover:bg-state-ready/90 disabled:opacity-50">
                    <CheckCircle size={11} /> {finalizing === r.id ? "Finalising…" : "Finalise"}
                  </Button>
                )}
                {r.status !== "finalized" && r.status !== "paid" && permissionsRead && !mayFinalize && (
                  <span className="text-2xs text-ps-label">Finalising needs permission to finalise payroll runs, so the button is not shown to you</span>
                )}
                {(r.status === "finalized" || r.status === "paid") && (
                  <span className="text-2xs text-state-ready flex items-center gap-1"><CheckCircle size={11} /> {r.status === "paid" ? "Paid" : "Finalised"}</span>
                )}
                {/* A DRAFT CAN BE FIXED (PAY-21). Recompute rebuilds the month
                    from the master data as it stands now — the attendance just
                    entered, the salary revision just recorded, the employee
                    just added. Delete is for a run that should not exist at
                    all, and it is what makes the month creatable again. */}
                {r.status !== "finalized" && r.status !== "paid" && (
                  <Button variant="plain" size="none" onClick={() => recomputeRun(r.id)} disabled={rebuilding === r.id}
                    title="Rebuild this month's slips from the employee master, attendance and salary revisions as they stand now"
                    className="flex items-center gap-1 text-2xs px-2.5 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-50">
                    <RefreshCw size={11} /> {rebuilding === r.id ? "Rebuilding…" : "Recompute"}
                  </Button>
                )}
                {r.status !== "finalized" && r.status !== "paid" && (
                  confirmDelete === r.id ? (
                    <span className="flex items-center gap-1">
                      <Button variant="plain" size="none" onClick={() => deleteRun(r.id)} disabled={rebuilding === r.id}
                        className="text-2xs px-2.5 py-1.5 bg-state-problem text-white rounded-lg hover:bg-state-problem/90 disabled:opacity-50">
                        Delete {formatMonthYear(r.month)}?
                      </Button>
                      <button onClick={() => setConfirmDelete(null)}
                        className="text-2xs px-2 py-1.5 text-ps-label hover:text-ps-body">
                        Cancel
                      </button>
                    </span>
                  ) : (
                    <button onClick={() => setConfirmDelete(r.id)}
                      title="Throw this draft away — the month becomes creatable again"
                      className="text-2xs px-2.5 py-1.5 border border-state-problem-border rounded-lg hover:bg-state-problem-hover text-state-problem">
                      Delete
                    </button>
                  )
                )}
              </div>
            </div>

            {selectedRun === r.id && (
              <div className="border-t border-ps-border px-4 py-3">
                {loadingSlips ? (
                  <TableSkeleton cols={7} rows={3} bare />
                ) : slipsFailed ? (
                  <div className="text-center py-6">
                    <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load slips — the request failed or timed out.</p>
                    <button onClick={() => fetchSlips(r.id)} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
                  </div>
                ) : (
                  <>
                    {/* apex-payroll-yearend-04 (code half): a confirmed real
                        case — a slip generated with days_present=26 while the
                        matching attendance record was entered later showing
                        24 — with nothing on this screen to say the figures no
                        longer match what was entered. The server only ever
                        sets this on a draft/review run (a finalised one is
                        immutable), so seeing it here means Recompute, above,
                        is live and worth pressing. */}
                    {slips.some(s => s.attendance_changed_since_compute) && (
                      <div className="mb-2 flex items-center gap-2 rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2">
                        <RefreshCw size={12} className="text-state-attention shrink-0" />
                        <p className="text-2xs text-state-attention">
                          Recompute recommended — attendance changed since this draft
                          was generated
                          {slips.filter(s => s.attendance_changed_since_compute).length > 1
                            ? ` (${slips.filter(s => s.attendance_changed_since_compute).length} employees affected)`
                            : ` (${slips.find(s => s.attendance_changed_since_compute)?.payroll_employees?.name ?? "1 employee"})`}
                          . Use Recompute above to rebuild this month&apos;s slips.
                        </p>
                      </div>
                    )}
                    {slipPdfError && (
                      <p className="text-2xs text-state-problem font-medium mb-2" role="alert">{slipPdfError}</p>
                    )}
                    <ListSearch list={list} label="Search the employees of this run" />
                    <div className="ps-table-scroll"><table className="w-full text-2xs">
                      <thead>
                        <tr className="border-b border-ps-border bg-ps-bg">
                          {([["Employee", "employee"], ["Gross", "gross"], ["PF (Emp)", "pf"], ["ESI (Emp)", "esi"], ["PT", "pt"], ["TDS", "tds"], ["Other", ""], ["Net", "net"], ["Payslip", ""]] as const).map(([h, by]) => by
                            ? <SortTh key={h} list={list} by={by} className="py-1.5 px-2 text-left text-3xs font-semibold text-ps-label">{h}</SortTh>
                            : <th key={h} className="py-1.5 px-2 text-left text-3xs font-semibold text-ps-label">{h}</th>)}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {list.rows.map(s => (
                          <tr key={s.id} className="hover:bg-ps-bg">
                            <td className="py-1.5 px-2 text-ps-ink font-medium">
                              {s.payroll_employees?.name}
                              {s.attendance_changed_since_compute && (
                                <span title="Attendance changed since this slip was generated"
                                  className="ml-1.5 text-3xs text-state-attention">●</span>
                              )}
                            </td>
                            <td className="py-1.5 px-2 font-mono text-ps-ink">{fmt(s.gross_paise)}</td>
                            <td className="py-1.5 px-2 font-mono text-money-out">
                              {fmt(s.pf_employee_paise)}
                              {s.pf_on_actual_wages && (
                                <span title="PF on actual wages (elected) — not limited to the wage ceiling"
                                  className="ml-1 text-3xs text-ps-hint">actual</span>
                              )}
                              {!!s.pf_voluntary_paise && (
                                <span className="block font-sans text-3xs text-ps-label">{fmt(s.pf_voluntary_paise)} of it voluntary</span>
                              )}
                              {s.pf_wages_other_reading_paise != null && s.pf_wages_paise != null && (
                                <span className="block font-sans text-3xs text-ps-label">
                                  on a wage of {fmt(s.pf_wages_paise)}; {fmt(s.pf_wages_other_reading_paise)} with the employer&apos;s PF{" "}
                                  {s.pf_wages_employer_pf_counted ? "left out" : "counted"}
                                  {s.one_time_pf_wages_paise ? ", before one-off pay" : ""}
                                </span>
                              )}
                            </td>
                            <td className="py-1.5 px-2 font-mono text-money-out">{fmt(s.esi_employee_paise)}</td>
                            <td className="py-1.5 px-2 font-mono text-money-out">{fmt(s.pt_paise)}</td>
                            <td className="py-1.5 px-2 font-mono text-money-out">{fmt(s.tds_paise)}</td><OtherDeductions of={s} className="py-1.5 px-2 font-mono text-money-out" />
                            <td className="py-1.5 px-2 font-mono font-semibold text-money-in">{fmt(s.net_paise)}</td>
                            <td className="py-1.5 px-2">
                              <button
                                onClick={() => downloadSlipPdf(s.id)}
                                disabled={slipPdfBusy === s.id}
                                title="Download this employee's payslip as a PDF"
                                className="flex items-center gap-1 text-2xs text-link hover:text-link-hover disabled:opacity-50"
                              >
                                <Download size={11} /> {slipPdfBusy === s.id ? "…" : "PDF"}
                              </button>
                            </td>
                          </tr>
                        ))}

                        <NoMatchRow list={list} span={9} />
                      </tbody>
                      <tfoot>
                        <tr className="border-t-2 border-ps-border font-semibold">
                          <td className="py-1.5 px-2 text-ps-ink text-3xs">TOTAL</td>
                          <td className="py-1.5 px-2 font-mono text-ps-ink">{fmt(r.total_gross_paise)}</td>
                          {/* Summed from the slips already on screen, the same
                              way Gross and Net are — PF/ESI/PT/TDS used to be a
                              blank colSpan here although every row above it
                              carries a figure. */}
                          <td className="py-1.5 px-2 font-mono text-money-out">{fmt(slips.reduce((sum, s) => sum + s.pf_employee_paise, 0))}</td>
                          <td className="py-1.5 px-2 font-mono text-money-out">{fmt(slips.reduce((sum, s) => sum + s.esi_employee_paise, 0))}</td>
                          <td className="py-1.5 px-2 font-mono text-money-out">{fmt(slips.reduce((sum, s) => sum + s.pt_paise, 0))}</td>
                          <td className="py-1.5 px-2 font-mono text-money-out">{fmt(slips.reduce((sum, s) => sum + s.tds_paise, 0))}</td><OtherDeductions of={slips} className="py-1.5 px-2 font-mono text-money-out" />
                          <td className="py-1.5 px-2 font-mono text-money-in">{fmt(r.total_net_paise)}</td>
                          <td className="py-1.5 px-2" />
                        </tr>
                      </tfoot>
                    </table></div>
                  </>
                )}
              </div>
            )}
          </div>
        ))}
        </>
        )}
      </div>
    </div>
  );
}
