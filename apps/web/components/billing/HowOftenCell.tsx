"use client";

import { useState } from "react";
import { Select } from "@/components/ui/field";
import { api } from "@/lib/api";
import { BILLING_CYCLES, type BillingCycle } from "@/lib/billing/recurringFees";
import { failureSentence } from "@/lib/api/failureSentence";

/** How often an engagement's fee is charged. One made from a signed letter does not say, because a letter's fee carries no period, so it is asked here and is in no
 *  yearly figure until it is answered (POST-A-998). */
export function HowOftenCell({ engagementId, service, cycle, onRecorded }: {
  engagementId: string; service: string; cycle: BillingCycle | null; onRecorded: () => void;
}) {
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (cycle) return <>{cycle}</>;

  async function record(chosen: string) {
    const said = BILLING_CYCLES.find((c) => c === chosen);
    if (!said || saving) return;
    setSaving(true);
    setProblem(null);
    try {
      const res = await api.engagements.update(engagementId, { billing_cycle: said });
      if (!res.success) throw new Error(res.error || "It was not recorded.");
      onRecorded();
    } catch (e) {
      setProblem(failureSentence(e, "It was not recorded.", "write"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <Select aria-label={`How often the fee for ${service} is charged`} value="" disabled={saving} onChange={(e) => void record(e.target.value)} className="py-1 w-auto text-xs">
        <option value="">Not recorded: choose</option>
        {BILLING_CYCLES.map((c) => <option key={c} value={c}>{c}</option>)}
      </Select>
      {problem && <p role="alert" className="text-xs text-state-problem">{problem}</p>}
    </>
  );
}
