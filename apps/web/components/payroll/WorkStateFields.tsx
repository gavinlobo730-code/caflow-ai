"use client";

/** Where an employee works, asked of everyone, and what payroll does about it there (POST-A-996). Part of the one employee form (AddEmployeeModal). Every State
 *  is offered, and the two notes under it are the server's: what is worked out for that State, and what is not. */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { GreaterChennaiFields } from "@/components/payroll/GreaterChennaiFields";
import { TAMIL_NADU, type ChennaiForm } from "@/lib/payroll/greaterChennai";
import type { StateLevy, WorkState } from "@/lib/payroll/workState";
import { Select } from "@/components/ui/field";

/** The States, or null with a sentence while they are not here. */
export function useWorkStates(): { states: WorkState[] | null; error: string | null } {
  const [states, setStates] = useState<WorkState[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    api.payroll.workStates()
      .then(res => {
        const read = objectWithLists<{ states: WorkState[] }>(res?.data, "states")?.states ?? [];
        if (!current) return;
        // `objectWithLists` gives an answer that carries no list an empty one, and there is no such thing as no States.
        if (read.length) setStates(read); else setError("The list of States could not be read.");
      })
      .catch(e => { if (current) setError(failureSentence(e, "The list of States could not be read.", "read")); });
    return () => { current = false; };
  }, []);
  return { states, error };
}

const WIDE = "col-span-2 max-sm:col-span-1";
const LABEL = "block text-xs font-medium text-ps-body mb-1";
const HINT = "block text-3xs text-ps-hint mt-1 leading-tight";

function Levy({ what, levy }: { what: string; levy: StateLevy }) {
  return (
    <p className={`text-2xs leading-tight ${levy.status === "not_built" ? "text-state-attention" : "text-ps-label"}`}>
      <span className="font-medium">{what}:</span> {levy.note}
    </p>
  );
}

export function WorkStateFields({ states, error, value, stored, onChange, charged, onCharged, chennai, onChennai, leftOut, onLeftOut }: {
  states: WorkState[] | null; error: string | null;
  value: string; stored: string | null; onChange: (code: string) => void;
  charged: boolean; onCharged: (charged: boolean) => void;
  chennai: ChennaiForm; onChennai: (next: ChennaiForm) => void;
  leftOut: string; onLeftOut: (reason: string) => void;
}) {
  const known = states?.find(s => s.code === value) ?? null;
  const reasons = known?.labour_welfare_fund?.leaves_out ?? [];
  return (
    <>
      <div className={WIDE}>
        <label htmlFor="work-state" className={LABEL}>State they work in</label>
        <Select id="work-state" value={value} onChange={e => onChange(e.target.value)} disabled={!states}>
          {!stored && <option value="">{states ? "Not recorded" : "Reading the States…"}</option>}
          {value && !known && <option value={value}>{value}{states ? " (not a State on the list)" : ""}</option>}
          {(states ?? []).map(s => <option key={s.code} value={s.code}>{s.name}</option>)}
        </Select>
        {error && <span role="alert" className="block text-2xs text-state-problem mt-1">{error} Close this form and open it again to choose one.</span>}
        {states && !value && (
          <span className={HINT}>
            Professional tax and the Labour Welfare Fund are each State&apos;s own. Until this is chosen neither is worked out, and every payroll run says so.
          </span>
        )}
      </div>
      {known && (
        <div className={`${WIDE} space-y-1.5`}>
          <Levy what="Professional tax" levy={known.professional_tax} />
          <Levy what="Labour Welfare Fund" levy={known.labour_welfare_fund} />
          <label htmlFor="pt-charged" className="flex items-start gap-2 text-sm text-ps-body pt-1">
            <input type="checkbox" id="pt-charged" className="mt-0.5" checked={charged} onChange={e => onCharged(e.target.checked)} />
            <span>
              The State&apos;s professional tax applies to them
              <span className="block text-2xs text-ps-hint">Untick only for somebody its Act leaves out.</span>
            </span>
          </label>
        </div>
      )}
      {value === TAMIL_NADU && <GreaterChennaiFields value={chennai} onChange={onChennai} />}
      {reasons.length > 0 && (
        <div className={WIDE}>
          <label htmlFor="lwf-left-out-as" className={LABEL}>Labour Welfare Fund</label>
          <Select id="lwf-left-out-as" value={leftOut} onChange={e => onLeftOut(e.target.value)}>
            <option value="">Counted: the State&apos;s fund is taken for them</option>
            {reasons.map(r => <option key={r.value} value={r.value}>Left out: {r.label.charAt(0).toLowerCase() + r.label.slice(1)}</option>)}
          </Select>
          <span className={HINT}>Taken only once Payroll Setup says the State&apos;s Act reaches this client.</span>
        </div>
      )}
    </>
  );
}
