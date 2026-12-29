"use client";

/**
 * WHAT ELSE A JOINT OPTION FOR PROVIDENT FUND SAYS (POST-B-161): a wage below the whole one, and pension on higher wages for a member EPFO has accepted. The option itself is ticked on
 * the employee's Profile; without it these do nothing, and the server says so. The rules, the refusals and the sentences beside the boxes are the server's.
 */
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { failureSentence } from "@/lib/api/failureSentence";
import { pfTermsApi, type PfTerms } from "@/lib/api/pfTerms";
import { objectOrNull } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useDirtyFields, useReportDirty } from "@/lib/forms/useDirtyFields";
import { AMOUNT_MAY_LOOK_LIKE, paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";

export function PfTermsSection({ employeeId, clientId, onDirtyChange }: { employeeId: string; clientId: string; onDirtyChange: (dirty: boolean) => void }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const [held, setHeld] = useState<PfTerms | null>(null);
  const [agreed, setAgreed] = useState("");
  const [from, setFrom] = useState("");
  const [reference, setReference] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const { flight } = useSingleFlight();
  const { dirty, markSaved } = useDirtyFields({ agreed, from, reference });
  useReportDirty(onDirtyChange, dirty);

  const show = useCallback((terms: PfTerms) => {
    setHeld(terms);
    setAgreed(terms.agreed_wage_paise === null ? "" : rupeeInputFromPaise(terms.agreed_wage_paise));
    setFrom(terms.higher_pension_from ?? "");
    setReference(terms.higher_pension_reference ?? "");
    markSaved();
  }, [markSaved]);

  const load = useCallback(async () => {
    try {
      const res = await pfTermsApi.read(clientId, employeeId);
      const terms = objectOrNull<PfTerms>(res.data);
      if (!res.success || !terms) throw new Error(res.error ?? "The terms of the option could not be read.");
      show(terms);
      setProblem(null);
    } catch (e) {
      setProblem(failureSentence(e, "The terms of the option could not be read.", "read"));
    }
  }, [clientId, employeeId, show]);
  useEffect(() => { void load(); }, [load]);

  async function save() {
    setProblem(null); setSaved(false);
    const paise = agreed.trim() === "" ? null : paiseFromRupeeInput(agreed);
    if (agreed.trim() !== "" && paise === null) { setProblem(`The agreed wage is not readable. ${AMOUNT_MAY_LOOK_LIKE}`); return; }
    try {
      const res = await pfTermsApi.keep({ client_id: clientId, employee_id: employeeId, agreed_wage_paise: paise, higher_pension_from: from || null, higher_pension_reference: reference.trim() || null });
      const terms = objectOrNull<PfTerms>(res.data);
      if (!res.success || !terms) throw new Error(res.error ?? "That was not saved.");
      show(terms);
      setSaved(true);
    } catch (e) {
      setProblem(failureSentence(e, "That was not saved.", "write"));
    }
  }

  if (!held) return problem ? <Callout tone="problem">{problem}</Callout> : <LoadingRegion label="Loading the terms of the option"><SkeletonText lines={3} /></LoadingRegion>;
  return (
    <div className="space-y-4 text-xs text-ps-body">
      {!held.has_the_option && <Callout tone="note">This employee has no joint option on record, so provident fund is on the wage ceiling. Record it under Profile first.</Callout>}
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className="space-y-1.5">
        <Field label="Wage the option states, a month (₹)"><Input size="sm" inputMode="decimal" value={agreed} disabled={!mayWrite} placeholder="The whole wage" onChange={(e) => setAgreed(e.target.value)} /></Field>
        <p className="text-2xs text-ps-hint">{held.notes.agreed}</p>
      </div>
      <div className="space-y-1.5">
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <Field label="Pension on higher wages from"><Input size="sm" type="month" value={from} disabled={!mayWrite} onChange={(e) => setFrom(e.target.value)} /></Field>
          <Field label="EPFO's reference for it"><Input size="sm" value={reference} maxLength={200} disabled={!mayWrite} onChange={(e) => setReference(e.target.value)} /></Field>
        </div>
        <p className="text-2xs text-ps-hint">{held.notes.pension}</p>
      </div>
      <p className="text-2xs text-ps-hint">{held.notes.paper}</p>
      {mayWrite && (
        <div className="flex items-center justify-end gap-3">
          {saved && !dirty && <span role="status">Saved. A draft payroll takes it in when it is computed again.</span>}
          <Button size="sm" flight={flight} disabled={!dirty} onClick={() => save()}>Save</Button>
        </div>
      )}
    </div>
  );
}
