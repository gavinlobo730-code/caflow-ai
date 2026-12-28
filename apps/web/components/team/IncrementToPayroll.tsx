"use client";

/**
 * An appraisal's increment carried into the firm's own payroll (POST-A-589). The server works the increment into the heads of the salary and says what to know
 * first (a month already paid, a start in the middle of a month); this shows the salary before and after and asks once. Where it cannot be done yet, the
 * server's sentence says what to do, and there is nothing to press.
 */
import { useEffect, useState } from "react";
import { api, type IncrementPlan } from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Modal } from "@/components/ui/modal";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

export function IncrementToPayrollDialog({ memberName, memberId, financialYear, onClose, onCarried }: {
  memberName: string; memberId: string; financialYear: string; onClose: () => void; onCarried: () => void;
}) {
  const [plan, setPlan] = useState<IncrementPlan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let live = true;
    api.team.incrementPlan(memberId, financialYear).then((r) => {
      if (!live) return;
      const p = objectWithLists<IncrementPlan>(r.data, "before", "after", "notes");
      if (p) setPlan(p); else setError("The server answered with something unreadable.");
    }).catch((e) => { if (live) setError(e instanceof Error ? e.message : "The salary could not be read."); });
    return () => { live = false; };
  }, [memberId, financialYear]);

  async function carry() {
    if (saving) return;
    setSaving(true); setError(null);
    try {
      await api.team.carryIncrement(memberId, financialYear);
      onCarried();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The salary was not changed.");
    } finally {
      setSaving(false);
    }
  }

  const ready = plan !== null && !plan.why_not;
  // A head that is nil before and after is not part of this salary.
  const heads = arrayOrEmpty<{ head: string; paise: number }>(plan?.before).map((b, i) => ({ head: b.head, was: b.paise, now: plan?.after[i]?.paise ?? 0 }))
    .filter((h) => h.was !== 0 || h.now !== 0);

  return (
    <Modal title={`Carry ${memberName}'s increment into payroll`} maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={saving}>{ready ? "Cancel" : "Close"}</Button>
          {ready && <Button size="sm" onClick={carry} disabled={saving}>{saving ? "Saving…" : `Set this salary from ${formatDate(plan.effective_from ?? "")}`}</Button>}
        </div>
      }>
      <div className="space-y-3 text-sm">
        {!plan && !error && <LoadingRegion label="Working out the salary"><SkeletonText lines={5} /></LoadingRegion>}
        {plan?.why_not && <Callout tone="attention">{plan.why_not}</Callout>}
        {ready && (
          <>
            <p className="text-xs text-ps-body">
              {formatPaise(plan.increment_paise)} a month is added to {plan.employee?.name ?? memberName}&apos;s salary, spread over its heads in the
              proportion they have now.
            </p>
            <div className="overflow-x-auto"><table className="w-full text-xs">
              <thead>
                <tr className="border-b border-ps-border bg-ps-bg text-left text-ps-label">
                  <th className="py-1.5 pl-2 font-medium">A month</th>
                  <th className="py-1.5 text-right font-medium">Now</th>
                  <th className="py-1.5 text-right font-medium">From {formatDate(plan.effective_from ?? "")}</th>
                </tr>
              </thead>
              <tbody>
                {heads.map((h) => (
                  <tr key={h.head} className="border-b border-ps-border/60">
                    <td className="py-1.5 pl-2 text-ps-body">{h.head}</td>
                    <td className="py-1.5 text-right tabular-nums text-ps-body">{formatPaise(h.was)}</td>
                    <td className="py-1.5 text-right tabular-nums text-ps-ink">{formatPaise(h.now)}</td>
                  </tr>
                ))}
                <tr className="font-semibold text-ps-ink">
                  <td className="py-1.5 pl-2">Total</td>
                  <td className="py-1.5 text-right tabular-nums">{formatPaise(plan.before_total_paise)}</td>
                  <td className="py-1.5 text-right tabular-nums">{formatPaise(plan.after_total_paise)}</td>
                </tr>
              </tbody>
            </table></div>
            {plan.notes.map((n) => <Callout key={n} tone="note">{n}</Callout>)}
          </>
        )}
        {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
