"use client";

/** One payment whose tax goes with a statement of its own, as the CA records it (POST-A-592). The boxes of each kind are `lib/tds/ownStatements`; nothing is worked out here. */
import { useState } from "react";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input, Select } from "@/components/ui/field";
import { DateInput } from "@/components/ui/date-input";
import { failureSentence } from "@/lib/api/failureSentence";
import { arrayOrEmpty } from "@/lib/api/shape";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { bpsFromPercentInput } from "@/lib/money/rupeeInput";
import {
  asked, FACTS, KINDS, kindOf, PAYEE, startingFacts, startingPayee, typedFrom, whatIsSent, whatIsWrong, type Box, type OtherPayer, type OwnStatement, type Said, type Statement, type StatementKind, type Typed,
} from "@/lib/tds/ownStatements";
import { keepOwnStatement } from "@/lib/tds/ownStatementRequests";
const SHARE: Box = { key: "share_bps", label: "Share", how: "percent" };

function starting(row: OwnStatement | null) {
  const kind: StatementKind = row?.kind ?? "property";
  const facts = row?.facts ?? {};
  const others = arrayOrEmpty<OtherPayer>(facts.other_payers);
  return {
    kind, event_on: row?.event_on ?? "", deducted_on: row?.deducted_on ?? "", stamp_method: String(facts.stamp_method ?? ""), facts: startingFacts(kind, row ? facts : undefined),
    client_share: typedFrom(SHARE, facts.client_share_bps ?? 10_000),
    others: others.map((o): Typed => ({ name: o.name, pan: o.pan ?? "", share_bps: typedFrom(SHARE, o.share_bps) })),
    payees: row ? arrayOrEmpty<Said>(row.payees).map((p) => startingPayee(kind, p)) : [startingPayee(kind)],
  };
}

/** One box of the form, whatever it holds. */
function OneBox({ box, id, value, onChange, dates }: { box: Box; id: string; value: string; onChange: (value: string) => void; dates: ReturnType<typeof useDateProblems> }) {
  const wide = box.wide ? "sm:col-span-2" : undefined;
  if (box.how === "day") {
    return (
      <div className={wide}>
        <label htmlFor={id} className="mb-1 block text-xs font-medium text-ps-label">{box.label}</label>
        <DateInput id={id} aria-label={`${box.label}`} value={value} onChange={onChange} onStateChange={dates.watch(id, box.label)} />
      </div>
    );
  }
  const choices = box.how === "yes_no" ? ([["yes", "Yes"], ["no", "No"]] as const) : box.choices;
  return (
    <Field label={box.label} hint={box.hint} required={box.required} className={wide}>
      {choices
        ? <Select value={value} onChange={(e) => onChange(e.target.value)}>{!(box.required && value) && <option value="">Not said yet</option>}{choices.map(([k, words]) => <option key={k} value={k}>{words}</option>)}</Select>
        : <Input value={value} inputMode={box.how === "text" ? undefined : "decimal"} onChange={(e) => onChange(e.target.value)} />}
    </Field>
  );
}

export function OwnStatementDialog({ clientId, row, personOrHuf, onClose, onSaved }: {
  clientId: string; row: OwnStatement | null; personOrHuf: boolean; onClose: () => void; onSaved: (kept: OwnStatement) => void;
}) {
  const [f, setF] = useState(() => starting(row));
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dates = useDateProblems();
  const kind = kindOf(f.kind);
  const fact = (key: string) => (value: string) => setF((was) => ({ ...was, facts: { ...was.facts, [key]: value } }));
  const ofPayee = (i: number, key: string) => (value: string) => setF((was) => ({ ...was, payees: was.payees.map((p, n) => (n === i ? { ...p, [key]: value } : p)) }));
  const ofOther = (i: number, key: string) => (value: string) => setF((was) => ({ ...was, others: was.others.map((p, n) => (n === i ? { ...p, [key]: value } : p)) }));

  async function save() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    if (!f.event_on) { setErr(`${kind.day}: this has to be filled.`); return; }
    const others = kind.payers ? f.others : [];
    const clientShare = bpsFromPercentInput(f.client_share);
    if (kind.payers && !clientShare) { setErr("The client's share: type a percentage above 0, such as 100 or 33.33."); return; }
    const wrong = whatIsWrong(f.kind, f.facts, f.payees, others);
    if (wrong) { setErr(wrong); return; }
    const shared = kind.payers
      ? { client_share_bps: clientShare, other_payers: others.map((o) => ({ name: o.name, pan: o.pan || null, share_bps: bpsFromPercentInput(o.share_bps) })) } : {};
    const spread = f.kind === "property" || f.kind === "property_non_resident" ? { stamp_method: f.stamp_method || null } : {};
    setSaving(true); setErr(null);
    try {
      // Put together box by box, so the checker cannot follow it; the boxes' own names are the model's (`FACTS` and `PAYEE`).
      const statement = {
        kind: f.kind, event_on: f.event_on, deducted_on: f.deducted_on || null, facts: { ...whatIsSent(FACTS[f.kind], f.facts), ...shared, ...spread },
        payees: f.payees.map((p) => whatIsSent(PAYEE[f.kind], { ...f.facts, ...p })),
      } as unknown as Statement;
      onSaved(await keepOwnStatement(clientId, row?.id ?? null, statement));
    } catch (e) { setErr(failureSentence(e, "It was not saved.")); }
    finally { setSaving(false); }
  }

  const heading = "text-sm font-semibold text-ps-ink";
  return (
    <Modal title={row ? "Change this payment" : "Record a payment"} maxWidthClass="max-w-[820px]" onClose={() => { if (!saving) onClose(); }}
      note="What you do not know yet can stay empty. The statement will say what is still needed."
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" disabled={saving} onClick={onClose}>Cancel</Button>
          <Button size="sm" disabled={saving} onClick={save}>{saving ? "Working it out…" : "Save and work it out"}</Button>
        </div>
      }>
      <div className="space-y-5">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="What was paid for" className="sm:col-span-2">
            <Select value={f.kind} onChange={(e) => { const k = e.target.value as StatementKind; setF((was) => ({ ...was, kind: k, facts: startingFacts(k), payees: [startingPayee(k)], others: [], client_share: "100" })); }}>
              {KINDS.filter((k) => personOrHuf || k.key === "property" || k.key === f.kind).map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
            </Select>
          </Field>
          <OneBox id="own-event" box={{ key: "event_on", label: kind.day, how: "day" }} value={f.event_on} onChange={(v) => setF((was) => ({ ...was, event_on: v }))} dates={dates} />
          <div>
            <label htmlFor="own-deducted" className="mb-1 block text-xs font-medium text-ps-label">Day the tax was deducted</label>
            <DateInput id="own-deducted" value={f.deducted_on} notAfter={todayIstISO()} onChange={(v) => setF((was) => ({ ...was, deducted_on: v }))}
              onStateChange={dates.watch("own-deducted", "Day the tax was deducted", { afterMax: true })} />
          </div>
          {(f.kind === "property" || f.kind === "property_non_resident") && f.facts.mode !== "lumpsum" && (
            <Field label="Where the stamp duty value is more than the price" className="sm:col-span-2" hint="The section takes the higher of the two and does not say how it falls across instalments.">
              <Select value={f.stamp_method} onChange={(e) => setF((was) => ({ ...was, stamp_method: e.target.value }))}>
                <option value="">Not decided yet</option>
                <option value="at_the_last">Tax each instalment as paid, and the difference at the last one</option>
                <option value="in_proportion">Tax each instalment on its share of the stamp duty value</option>
              </Select>
            </Field>
          )}
          {asked(FACTS[f.kind], f.facts).map((b) => <OneBox key={b.key} id={`own-${b.key}`} box={b} value={f.facts[b.key] ?? ""} onChange={fact(b.key)} dates={dates} />)}
        </div>

        {f.payees.map((p, i) => (
          <fieldset key={i} className="rounded-lg border border-ps-border p-3">
            <legend className={`px-1 ${heading}`}>{kind.payee}{f.payees.length > 1 ? ` ${i + 1}` : ""}</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              {asked(PAYEE[f.kind], { ...f.facts, ...p }).map((b) => <OneBox key={b.key} id={`own-${i}-${b.key}`} box={b} value={p[b.key] ?? ""} onChange={ofPayee(i, b.key)} dates={dates} />)}
            </div>
            {f.payees.length > 1 && <Button variant="ghost" size="sm" className="mt-2" onClick={() => setF((was) => ({ ...was, payees: was.payees.filter((_, n) => n !== i) }))}>Take out {kind.payee.toLowerCase()} {i + 1}</Button>}
          </fieldset>
        ))}
        <Button variant="outline" size="sm" onClick={() => setF((was) => ({ ...was, payees: [...was.payees, { ...startingPayee(was.kind), ...(kind.payers ? { share_bps: "" } : {}) }] }))}>
          Add another {kind.payee.toLowerCase()}
        </Button>

        {kind.payers && (
          <div className="space-y-3 rounded-lg border border-ps-border p-3">
            <h3 className={heading}>Is anybody else the {kind.payers}?</h3>
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="The client's share (%)"><Input inputMode="decimal" value={f.client_share} onChange={(e) => setF((was) => ({ ...was, client_share: e.target.value }))} /></Field>
            </div>
            {f.others.map((o, i) => (
              <div key={i} className="grid items-end gap-3 sm:grid-cols-4">
                <Field label={`Other ${kind.payers} ${i + 1}`}><Input value={o.name ?? ""} onChange={(e) => ofOther(i, "name")(e.target.value)} /></Field>
                <Field label="PAN number"><Input value={o.pan ?? ""} onChange={(e) => ofOther(i, "pan")(e.target.value)} /></Field>
                <Field label="Share (%)"><Input inputMode="decimal" value={o.share_bps ?? ""} onChange={(e) => ofOther(i, "share_bps")(e.target.value)} /></Field>
                <Button variant="ghost" size="sm" onClick={() => setF((was) => ({ ...was, others: was.others.filter((_, n) => n !== i) }))}>Take out</Button>
              </div>
            ))}
            <Button variant="outline" size="sm" onClick={() => setF((was) => ({ ...was, others: [...was.others, { name: "", pan: "", share_bps: "" }] }))}>Add another {kind.payers}</Button>
          </div>
        )}
        {err && <Callout tone="problem">{err}</Callout>}
      </div>
    </Modal>
  );
}
