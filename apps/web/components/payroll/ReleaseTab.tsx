"use client";

/**
 * The Release tab of a client's Payroll (POST-A-133): what blocks a month from being released and the release itself. Loaded when opened.
 */
import { useCallback, useEffect, useState } from "react";
import { Play } from "lucide-react";
import { api } from "@/lib/api";
import { DisburseModal } from "@/components/payroll/DisburseModal";
import { usePermissions } from "@/lib/auth/AuthContext";
import { TransactionListSkeleton } from "@/components/ui/skeleton";
import { PayslipEmailsButton } from "@/components/payroll/PayslipEmails";
import { formatMonthYear } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { promptDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import type { PayrollRun } from "@/components/payroll/payrollShared";
import { apiFetch, fmt } from "@/components/payroll/payrollShared";

// ─── Release — lock, pay, reverse. One lifecycle, one place. ─────────────────
//
// WHAT WAS MISSING, AND WHY IT MATTERED
//
// Finalising posts a real, immutable general-ledger journal, and DISBURSING
// posts the payment. Until now the client workspace could finalise but not
// disburse and not reverse — those two lived only on the firm rail, behind a
// client dropdown. So the CA locked the month in one place and paid it in
// another, and the one action that undoes a release was on neither screen the
// month was worked from.
//
// Reverse is present but never primary, and it demands a reason: it writes two
// reversing journals and reopens the run, which is a correction to the books
// rather than an edit.

export function ReleaseTab({ clientId }: { clientId: string }) {
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [disburseRun, setDisburseRun] = useState<PayrollRun | null>(null);
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayFinalize = canDo("payroll", "finalize");                  // closed while the permissions are read

  const load = useCallback(async () => {
    setLoading(true); setLoadFailed(false);
    try {
      const res = await apiFetch<PayrollRun[]>(`/api/payroll/runs?client_id=${clientId}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); return; }
      setRuns(res.data || []);
    } catch { setLoadFailed(true); } finally { setLoading(false); }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function reverse(run: PayrollRun) {
    // A reason, because a reversal is answered for later. It is SENT with the
    // request and the server records it on the run's timeline and on the audit
    // log (not on the transition log, whose reason column means something
    // else); asking here means the CA writes it while they know why rather than
    // reconstructing it in June. It used to be collected, length-checked and
    // dropped, with this comment saying the server recorded it.
    const reason = await promptDialog({
      title: `Reverse payroll for ${run.month}?`,
      message: "This posts reversing journals for the accrual and, if paid, the "
        + "disbursement, then reopens the run for editing. Say why:",
      label: "Reason for the reversal",
      multiline: true,
      danger: true,
      confirmLabel: "Reverse",
    });
    if (reason === null) return;
    if (reason.trim().length < 10) {
      setMsg({ kind: "err", text: "A reversal needs a reason of at least ten characters." });
      return;
    }
    setBusy(run.id); setMsg(null);
    try {
      const res = await api.payroll.reverseRun(run.id, reason.trim()) as {
        success?: boolean; error?: string | null;
        data?: { loan_notes?: string[] } | null;
      };
      if (res?.success === false) { setMsg({ kind: "err", text: res.error ?? "Could not reverse the run." }); return; }
      // The reversal puts each borrower's loan balance back (PAY-08). It says
      // so only when it could NOT be exact — a run finalised before the
      // software recorded which loan each recovery came off, for an employee
      // with more than one. Shown as a warning rather than swallowed, because
      // the person who has to check the split is the one who just pressed
      // Reverse; a note lost here is a balance nobody revisits.
      const notes = res?.data?.loan_notes ?? [];
      setMsg(notes.length
        ? { kind: "err", text: `Payroll for ${run.month} reversed and reopened. ${notes.join(" ")}` }
        : { kind: "ok", text: `Payroll for ${run.month} reversed and reopened. Any loan recovery this run made has been put back.` });
      await load();
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : "Could not reverse the run." });
    } finally { setBusy(null); }
  }

  /** Finish a loan write-down a release left owed (POST-A-253). The server decides whether one is owed and skips every
   *  loan already on record, so a second press cannot take an instalment twice. */
  async function writeDownLoans(run: PayrollRun) {
    setBusy(run.id); setMsg(null);
    try {
      const res = await api.payroll.writeDownLoans(run.id) as {
        success?: boolean; error?: string | null; detail?: string;
        data?: { written_down?: number } | null;
      };
      if (res?.success === false) {
        setMsg({ kind: "err", text: res.error ?? (typeof res.detail === "string" ? res.detail : null)
          ?? "Could not write the loan balances down." });
        return;
      }
      setMsg({ kind: "ok", text: `Loan balances written down for ${run.month} (${res?.data?.written_down ?? 0} loan(s) updated).` });
      await load();
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : "Could not write the loan balances down." });
    } finally { setBusy(null); }
  }

  if (loading) return <div className="p-5"><TransactionListSkeleton rows={3} /></div>;

  return (
    <div className="p-5 space-y-4">
      {msg && (
        <p className={`text-xs px-3 py-2 rounded-lg ${msg.kind === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
          {msg.text}
        </p>
      )}
      {permissionsRead && !mayFinalize && runs.length > 0 && (
        <p className="text-xs text-ps-label">
          Recording a run&apos;s payment, writing its loans down and reversing it need permission to finalise payroll runs, so those buttons are not shown to you.
        </p>
      )}

      {loadFailed ? (
        <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
          <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load the runs.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : runs.length === 0 ? (
        <EmptyState
          icon={<Play size={28} />}
          className="py-10"
          title="No payroll runs yet"
          description="A run is released from the Register tab, so compute one there first."
          action={
            <EmptyStateActions>
              <EmptyStateAction requires={["payroll", "write"]} icon={<Play size={14} />} label="Go to Register"
                href={`/clients/${clientId}/payroll?tab=register`} />
            </EmptyStateActions>
          }
        />
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-ps-bg border-b border-ps-border text-3xs font-semibold text-ps-label uppercase">
                <th className="px-3 py-2 text-left">Month</th>
                <th className="px-3 py-2 text-left">State</th>
                <th className="px-3 py-2 text-right">Net pay</th>
                <th className="px-3 py-2"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {runs.map((r) => {
                const paid = r.status === "paid", finalized = r.status === "finalized";
                return (
                  <tr key={r.id}>
                    <td className="px-3 py-2 font-medium text-ps-ink">{formatMonthYear(r.month)}</td>
                    <td className="px-3 py-2">
                      <span className={`px-2 py-0.5 rounded text-2xs ${
                        paid ? "bg-state-ready-surface text-state-ready"
                        : finalized ? "bg-state-working-surface text-state-working"
                        : "bg-ps-muted text-ps-label"}`}>
                        {paid ? "Paid" : finalized ? "Finalised" : "Draft"}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right font-mono">{r.total_net_paise != null ? fmt(r.total_net_paise) : "—"}</td>
                    <td className="px-3 py-2"><div className="flex flex-wrap justify-end gap-2">
                      {(finalized || paid) && <PayslipEmailsButton runId={r.id} month={r.month} />}
                      {/* Write loans down, Record payment and Reverse ask `payroll` `finalize` (Partner only), as Finalise does (POST-A-455). */}
                      {(finalized || paid) && r.loan_writedown_owed_at && mayFinalize && (
                        <Button variant="plain" size="none" onClick={() => writeDownLoans(r)} disabled={busy === r.id}
                          title="This run was released but its loan balances were not all written down"
                          className="px-3 py-1 border border-state-attention-border bg-state-attention-surface text-state-attention rounded-lg disabled:opacity-50">
                          {busy === r.id ? "Writing down…" : "Write loans down"}
                        </Button>
                      )}
                      {finalized && mayFinalize && (
                        <button onClick={() => setDisburseRun(r)} disabled={busy === r.id}
                          className="px-3 py-1 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
                          Record payment
                        </button>
                      )}
                      {(finalized || paid) && mayFinalize && (
                        // Never primary. It is a correction to posted books.
                        <Button variant="plain" size="none" onClick={() => reverse(r)} disabled={busy === r.id}
                          className="px-3 py-1 border border-ps-border rounded-lg text-ps-label hover:bg-state-problem-hover hover:text-state-problem disabled:opacity-50">
                          {busy === r.id ? "Reversing…" : "Reverse"}
                        </Button>
                      )}
                      {!finalized && !paid && (
                        <span className="text-2xs text-ps-hint">
                          {mayFinalize ? "Finalise it under Register" : "Someone who may finalise payroll runs finalises it under Register"}
                        </span>
                      )}
                    </div></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {disburseRun && (
        <DisburseModal
          run={{ ...disburseRun, client_id: clientId }}
          onClose={() => setDisburseRun(null)}
          onDone={(text: string) => { setDisburseRun(null); setMsg({ kind: "ok", text }); load(); }}
        />
      )}
    </div>
  );
}
