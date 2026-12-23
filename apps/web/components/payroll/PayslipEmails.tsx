"use client";
/**
 * Who has been emailed that their payslip is ready, for one released payroll run (POST-B-158, the owner's decision of 1-12-2026).
 *
 * The release sends these by itself; this is where a CA sees who was told, who was not and why, and sends again to whoever was missed.
 * Every state and sentence is the server's, and so is who gets a mail: nobody gets a second one for the same release. The mail holds a
 * link and no figure. The list is read only when the button is pressed, because opening it is a look at who is on the payroll.
 */
import { useCallback, useEffect, useState } from "react";
import { Mail } from "lucide-react";
import { api } from "@/lib/api";
import type { PayslipEmails as View } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate, formatMonthYear } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const FAILED = "Who has been emailed did not load.";

export function PayslipEmailsButton({ runId, month }: { runId: string; month: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="plain" size="none" onClick={() => setOpen(true)} className="px-3 py-1 border border-ps-border rounded-lg text-ps-label hover:bg-ps-bg">
        Payslip emails
      </Button>
      {open && <PayslipEmailsDialog runId={runId} month={month} onClose={() => setOpen(false)} />}
    </>
  );
}

function PayslipEmailsDialog({ runId, month, onClose }: { runId: string; month: string; onClose: () => void }) {
  const { can } = usePermissions();
  const maySend = can("payroll", "write");
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  const read = useCallback(async () => {
    setError(null);
    try {
      const res = await api.payroll.payslipEmails(runId);
      const got = res?.success ? objectWithLists<View>(res.data, "rows") : null;
      if (!got) throw new Error(res?.error || FAILED);
      setView(got);
    } catch (e) {
      setError(failureSentence(e, FAILED));
    }
  }, [runId]);
  useEffect(() => { void read(); }, [read]);

  async function send() {
    if (sending) return;
    setSending(true); setError(null);
    try {
      const res = await api.payroll.sendPayslipEmails(runId);
      const got = res?.success ? objectWithLists<View>(res.data, "rows") : null;
      if (!got) { setError(res?.error || "The emails were not sent."); return; }
      setView(got);
    } catch (e) {
      setError(failureSentence(e, "The emails were not sent.", "write"));
    } finally { setSending(false); }
  }

  return (
    <Modal title={`Payslip emails, ${formatMonthYear(month)}`} maxWidthClass="max-w-lg" onClose={() => { if (!sending) onClose(); }}
      note="Each employee who uses the employee portal gets one email with a link to it and no figures. They can switch it off for themselves."
      footer={
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button type="button" variant="outline" size="sm" disabled={sending} onClick={onClose}>Close</Button>
          {maySend && view?.can_send && (
            <Button type="button" size="sm" className="gap-1.5" disabled={sending} onClick={() => send()}>
              <Mail size={14} /> {sending ? "Sending…" : `Email ${view.to_send} ${view.to_send === 1 ? "employee" : "employees"}`}
            </Button>
          )}
        </div>
      }>
      {error && (
        <div className="mb-3">
          <p role="alert" className="text-sm text-state-problem">{error}</p>
          {!view && <Button type="button" size="sm" variant="outline" className="mt-2" onClick={() => { void read(); }}>Try again</Button>}
        </div>
      )}
      {!view && !error && (
        <LoadingRegion label="Loading who has been emailed"><SkeletonText lines={4} /></LoadingRegion>
      )}
      {view && (
        <div className="space-y-3">
          {view.released_on && <p className="text-xs text-ps-label">Released on {formatDate(view.released_on)}.</p>}
          {view.why_not && <p role="status" className="text-sm text-ps-body">{view.why_not}</p>}
          {view.rows.length > 0 && (
            <ul className="divide-y divide-ps-border border border-ps-border rounded-lg">
              {view.rows.map((r) => (
                <li key={r.slip_id} className="px-3 py-2 text-xs sm:flex sm:justify-between sm:gap-4">
                  <span className="font-medium text-ps-ink">{r.name ?? "Employee"}{r.employee_code ? ` (${r.employee_code})` : ""}</span>
                  <span className={`block sm:text-right ${r.state === "emailed" ? "text-state-ready" : r.state === "failed" ? "text-state-problem" : "text-ps-body"}`}>
                    {r.said}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {view.rows.length > 0 && <p className="text-2xs text-ps-hint">{view.note}</p>}
        </div>
      )}
    </Modal>
  );
}
