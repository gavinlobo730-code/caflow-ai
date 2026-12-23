"use client";
/**
 * The employee's own switch for the "your payslip is ready" email (POST-B-158). On until they switch it off. The server says where it
 * goes and whether any such email is being sent at all, so a switch that does nothing today says so instead of promising a mail.
 */
import { useState } from "react";
import { api } from "@/lib/api";
import type { EmployeePayslipEmail } from "@/lib/api";
import { objectOrNull } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { Button } from "@/components/ui/button";

export function PayslipEmailChoice({ choice, onChange }: { choice: EmployeePayslipEmail; onChange: (c: EmployeePayslipEmail) => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function choose() {
    if (saving) return;
    setSaving(true); setError(null);
    try {
      const res = await api.portalSelf.choosePayslipEmail(!choice.enabled);
      const got = res?.success ? objectOrNull<EmployeePayslipEmail>(res.data) : null;
      if (!got) { setError(res?.error ?? "Your choice was not saved."); return; }
      onChange(got);
    } catch (e) {
      setError(failureSentence(e, "Your choice was not saved.", "write"));
    } finally { setSaving(false); }
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm mt-4">
      <div className="px-5 py-4 border-b border-ps-border">
        <h2 className="text-sm font-semibold text-ps-ink">Payslip emails</h2>
        <p className="text-xs text-ps-hint mt-0.5">An email with a link to this portal when a payslip is ready. It holds no figures.</p>
      </div>
      <div className="px-5 py-4 space-y-3">
        <p role="status" className="text-sm text-ps-body">
          {choice.enabled ? `On${choice.address ? `, sent to ${choice.address}` : ""}.` : "Off. You are not emailed when a payslip is ready."}
        </p>
        {choice.enabled && !choice.address && <p className="text-xs text-ps-body">No email address is held for you, so nothing can be sent. Ask your employer to add one.</p>}
        {choice.enabled && !choice.mail_on && <p className="text-xs text-ps-body">These emails are not being sent at the moment. Your payslips are here all the same.</p>}
        <Button type="button" size="sm" variant="outline" disabled={saving} onClick={() => choose()}>
          {saving ? "Saving…" : choice.enabled ? "Switch off" : "Switch on"}
        </Button>
        {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      </div>
    </div>
  );
}
