"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { LwfAnswer, LwfState } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
const LABEL = "text-2xs text-ps-label block";

/** Whether this client is an establishment the Labour Welfare Fund Act of Maharashtra or of Karnataka reaches (POST-A-934). What each Act says, and to whom,
 *  is the server's; this shows it and records the answer. Payroll deducts nothing until there is one. */
export function LabourWelfareFundCard({ clientId }: { clientId: string }) {
  const [data, setData] = useState<LwfAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const show = useCallback((answer: LwfAnswer) => {
    const read = objectWithLists<LwfAnswer>(answer, "states");
    if (read) setData(read); else setError("Couldn't read what is recorded for the Labour Welfare Fund.");
  }, []);
  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await api.payroll.labourWelfareFund(clientId);
      if (res?.data) show(res.data); else setError("Couldn't load what is recorded for the Labour Welfare Fund.");
    } catch (e) {
      setError(failureSentence(e, "Couldn't load what is recorded for the Labour Welfare Fund.", "read"));
    }
  }, [clientId, show]);
  useEffect(() => { void load(); }, [load]);

  const states = (data?.states ?? []).filter(s => s.staff > 0 || s.recorded);
  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">Labour Welfare Fund</h2>
        <p className="text-2xs text-ps-label mt-0.5">
          A small contribution some States take from employees and employers. It is worked out here for Maharashtra and Karnataka, and for a State whose
          amounts your firm recorded in Settings. For any other State that has one, the payroll run says it was not worked out.
        </p>
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {data && states.length === 0 && <p className="text-xs text-ps-ink">This client has no active employee recorded in a State whose fund is worked out here.</p>}
      {states.map(s => <StateAnswer key={s.state} clientId={clientId} state={s} onSaved={show} />)}
    </div>
  );
}

function StateAnswer({ clientId, state, onSaved }: { clientId: string; state: LwfState; onSaved: (answer: LwfAnswer) => void }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const held = state.recorded;
  const [reached, setReached] = useState<"" | "yes" | "no">(held ? (held.reached ? "yes" : "no") : "");
  const [since, setSince] = useState(held?.since ?? "");
  const [number, setNumber] = useState(held?.number ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const box = (name: string) => `lwf-${state.state}-${name}`;

  async function save() {
    if (!reached) { setError(`Say whether the ${state.act} reaches this client first.`); return; }
    if (reached === "yes" && dates.first) { dates.refuseWith(setError); return; }
    setBusy(true); setError(null); setSaved(false);
    try {
      const res = await api.payroll.saveLabourWelfareFund({
        client_id: clientId, state: state.state, reached: reached === "yes", since: reached === "yes" ? since || null : null, number: number.trim() || null });
      if (!res.success || !res.data) { setError(res.error || "Couldn't save the answer."); return; }
      onSaved(res.data);
      setSaved(true);
    } catch (e) {
      setError(failureSentence(e, "Couldn't save the answer.", "write"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label={`Labour Welfare Fund, ${state.name}`} className="border-t border-ps-border pt-3 space-y-2">
      <h3 className="text-xs font-semibold text-ps-ink">
        {state.name}: {held ? (held.reached ? `the Act reaches this client${held.since ? ` from ${formatDate(held.since)}` : ""}` : "the Act does not reach this client")
          : "not answered, so nothing is deducted"}
      </h3>
      <p className="text-2xs text-ps-body">{state.owed} {state.staff === 1 ? "1 active employee works" : `${state.staff} active employees work`} there.</p>
      {error && <Callout tone="problem">{error}</Callout>}
      <fieldset className="grid grid-cols-1 sm:grid-cols-3 gap-3" disabled={busy || !mayWrite}>
        <legend className="sr-only">Labour Welfare Fund, {state.name}</legend>
        <label className={`${LABEL} sm:col-span-3`}>Is this client {state.reaches}?
          <Select value={reached} onChange={e => { setReached(e.target.value as "" | "yes" | "no"); setSaved(false); }} size="sm" className="mt-1">
            <option value="">Not answered</option>
            <option value="yes">Yes: take the fund</option>
            <option value="no">No: nothing is owed</option>
          </Select>
        </label>
        {reached === "yes" && (
          <div>
            <label htmlFor={box("since")} className={LABEL}>Since (blank if from the start)</label>
            <DateInput id={box("since")} aria-label={`Since (blank if from the start), ${state.name}`} value={since} onChange={v => { setSince(v); setSaved(false); }}
              onStateChange={dates.watch("since", "Since")} size="sm" className="mt-1" />
          </div>
        )}
        {reached === "yes" && (
          <label className={`${LABEL} sm:col-span-2`}>Number with the {state.name} Labour Welfare Board (if it has one)
            <Input value={number} maxLength={60} onChange={e => { setNumber(e.target.value); setSaved(false); }} size="sm" className="mt-1" />
          </label>
        )}
      </fieldset>
      {mayWrite && (
        <div className="flex items-center gap-3">
          <Button size="sm" flight={flight} disabled={busy} onClick={() => save()}>{busy ? "Saving…" : "Save the answer"}</Button>
          {saved && <span role="status" className="text-2xs text-ps-label">Saved. A run already drafted keeps its figures until it is recomputed.</span>}
        </div>
      )}
    </section>
  );
}
