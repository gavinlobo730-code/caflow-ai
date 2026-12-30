"use client";

/**
 * A PAY HEAD WORKED OUT BY A FORMULA (POST-B-153). The text is typed here and nothing else is: whether it is a formula, what it gives each person and why it is refused are the server's.
 * It is tried on everybody before it is saved, because a slip in it reaches everybody who has the head.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input } from "@/components/ui/field";
import type { PayHead } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { payHeadFormulaApi, type FormulaHelp, type FormulaTried, type PayHeadFormula } from "@/lib/api/payHeadFormula";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatPaise } from "@/lib/money/format";
import { monthLabel } from "@/lib/purchases/rentMonths";

export function PayHeadFormulaForm({ clientId, head, help, onSaved, onCancel }: {
  clientId: string; head: PayHead; help: FormulaHelp | undefined; onSaved: (said: string) => Promise<void>; onCancel: () => void;
}) {
  const [text, setText] = useState("");
  const [from, setFrom] = useState("");
  const [tried, setTried] = useState<FormulaTried | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const ready = text.trim() !== "" && from !== "";

  async function tryIt() {
    setProblem(null); setTried(null);
    try {
      const res = await payHeadFormulaApi.tryIt(head.id, { client_id: clientId, formula: text, month: from });
      if (!res.success || !res.data) throw new Error(res.error ?? "The formula could not be tried.");
      setTried(objectWithLists<FormulaTried>(res.data, "people"));
    } catch (e) {
      setProblem(failureSentence(e, "The formula could not be tried.", "read"));
    }
  }

  async function keep() {
    setProblem(null);
    try {
      const res = await payHeadFormulaApi.keep(head.id, { client_id: clientId, formula: text, from_month: from });
      if (!res.success) throw new Error(res.error ?? "The formula was not saved.");
      await onSaved(`The formula of ${head.name} runs from ${monthLabel(from)}. Give the pay head to people "by its formula" for it to be used.`);
    } catch (e) {
      setProblem(failureSentence(e, "The formula was not saved.", "write"));
    }
  }

  return (
    <fieldset className="mt-2 rounded-xl border border-ps-border p-3 space-y-3">
      <legend className="px-1 text-2xs font-semibold text-ps-ink">Formula of {head.name}</legend>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
        <Field label="Formula" className="sm:col-span-2">
          <Input size="sm" value={text} maxLength={200} placeholder={help?.examples?.[0]} onChange={(e) => { setText(e.target.value); setTried(null); }} />
        </Field>
        <Field label="First salary month"><Input size="sm" type="month" value={from} onChange={(e) => { setFrom(e.target.value); setTried(null); }} /></Field>
      </div>
      {help && (
        <details className="text-2xs text-ps-label">
          <summary className="cursor-pointer text-link">What a formula can say</summary>
          <p className="mt-1">{help.how}</p>
          <p className="mt-1">Such as: {(help.examples ?? []).join("; ")}.</p>
          <ul className="mt-1 grid grid-cols-2 gap-x-4 max-sm:grid-cols-1">
            {(help.names ?? []).map((n) => <li key={n.name}><code className="text-ps-ink">{n.name}</code> {n.what}</li>)}
          </ul>
        </details>
      )}
      {tried && (
        <div>
          <p className="text-xs text-ps-body">
            For {monthLabel(from)}, a full month, this gives {tried.people.length === 1 ? "1 active employee" : `the ${tried.people.length} active employees`} {formatPaise(tried.total_paise)} together. Nothing is saved yet.
          </p>
          <ul className="mt-1 max-h-48 overflow-y-auto rounded-lg border border-ps-border divide-y divide-ps-border text-xs text-ps-body" aria-label="What the formula gives each person">
            {tried.people.map((p) => (
              <li key={p.employee_id} className="flex flex-wrap justify-between gap-2 px-2.5 py-1.5">
                <span>{p.name}</span><span className="tabular-nums">{formatPaise(p.amount_paise)}</span>
                {p.problem && <span className="basis-full text-2xs text-state-problem">{p.problem}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex items-center gap-3">
        <Button size="sm" variant={tried ? "secondary" : "default"} flight={flight} disabled={!ready} onClick={() => tryIt()}>Try it on everybody</Button>
        {tried && <Button size="sm" flight={flight} disabled={!ready} onClick={() => keep()}>Save the formula</Button>}
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}

/** The formulas a head has had, each from its month, and taking one away. */
export function PayHeadFormulas({ formulas, mayWrite, busy, onRemove }: {
  formulas: PayHeadFormula[]; mayWrite: boolean; busy: boolean; onRemove: (f: PayHeadFormula) => Promise<void>;
}) {
  const { flight } = useSingleFlight();
  return (
    <ul className="mt-1 space-y-0.5 text-2xs text-ps-label">
      {formulas.map((f) => (
        <li key={f.id} className="flex flex-wrap items-baseline gap-2">
          <span>From {monthLabel(f.from_month)}: <code className="text-ps-ink">{f.formula}</code></span>
          {mayWrite && <Button variant="plain" size="none" flight={flight} disabled={busy} aria-label={`Remove the formula from ${monthLabel(f.from_month)}`} onClick={() => onRemove(f)}
            className="text-state-problem hover:underline">Remove</Button>}
        </li>
      ))}
    </ul>
  );
}

/** "At an amount" or "by its formula", where the head has a formula to be worked out by. */
export function AmountOrFormula({ byFormula, onChange, className }: { byFormula: boolean; onChange: (byFormula: boolean) => void; className: string }) {
  return (
    <select aria-label="How the amount is known" value={byFormula ? "formula" : "amount"} onChange={(e) => onChange(e.target.value === "formula")} className={className}>
      <option value="amount">An amount I type</option>
      <option value="formula">Worked out by its formula</option>
    </select>
  );
}
