"use client";

/** A service whose credit went to the wrong office, shared again: a credit note to each that got too much and an invoice to each that is short, in a later month (Rule 39(2) and (3)). */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Field, Select } from "@/components/ui/field";
import type { Gstr6Part } from "@/components/gst/Gstr6Panel";
import { failureSentence } from "@/lib/api/failureSentence";
import { isdApi, type IsdLine, type IsdShare, type PutRight } from "@/lib/api/isd";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { dayToOffer, headsInWords, monthsAfter } from "@/lib/gst/isdMonth";
import { gstPeriodLabel } from "@/lib/gst/period";

const NOT_WORKED = "The correction could not be worked out.";

function Moves({ title, shares }: { title: string; shares: IsdShare[] }) {
  if (shares.length === 0) return null;
  return <div><p className="text-ps-label">{title}</p>{shares.map((s) => <p key={s.recipient} className="text-ps-body">{s.name}: {[headsInWords(s.eligible), headsInWords(s.ineligible)].filter(Boolean).join(", ")}</p>)}</div>;
}

export function Gstr6PutRight({ part, line, onClose }: { part: Gstr6Part; line: IsdLine; onClose: () => void }) {
  const { clientId, month, months, onDone } = part;
  const later = monthsAfter(month.period, months);
  const [chosen, setChosen] = useState<string[]>([]);
  const [everyone, setEveryone] = useState(false);
  const [period, setPeriod] = useState(later[0] ?? "");
  const [day, setDay] = useState(() => (later[0] ? dayToOffer(later[0], todayIstISO()) : ""));
  const [seen, setSeen] = useState<PutRight | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();

  if (later.length === 0) return <p className="mt-1 text-2xs text-ps-label">A correction goes in a later month&apos;s return, and none has begun yet. <Button variant="link" size="sm" onClick={onClose}>Close</Button></p>;

  async function send(keep: boolean) {
    setRefusal(null);
    if (!everyone && chosen.length === 0) { setRefusal("Choose who really used it."); return; }
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (keep && !day) { setRefusal("Enter the date of the documents."); return; }
    try {
      const res = await isdApi.putRight({ client_id: clientId, gstin: month.gstin, period, source_id: line.id, to_all: everyone, recipients: everyone ? [] : chosen, dated: keep ? day : null });
      const got = res.success ? objectWithLists<PutRight>(res.data, "take_back", "give") : null;
      if (!got) { setRefusal(res.error ?? NOT_WORKED); return; }
      if (!keep) { setSeen(got); return; }
      onClose();
      await onDone(`${line.number} is put right in ${gstPeriodLabel(period)}: ${(got.documents ?? []).map((d) => d.document_no).join(", ")}. Open that month to see them.`);
    } catch (e) { setRefusal(failureSentence(e, NOT_WORKED, "write")); }
  }

  const moves = (seen?.take_back ?? []).length + (seen?.give ?? []).length;
  const change = (run: () => void) => { setSeen(null); setRefusal(null); run(); };
  return (
    <div className="mt-2 space-y-2 rounded-lg border border-ps-border bg-ps-bg p-3" role="group" aria-label={`Put ${line.number} right`}>
      <fieldset className="space-y-1">
        <legend className="text-ps-label">Who really used it</legend>
        <label className="flex items-center gap-1.5 text-ps-body"><input type="checkbox" checked={everyone} onChange={(e) => change(() => setEveryone(e.target.checked))} /> Everyone</label>
        {!everyone && month.recipients.map((r) => (
          <label key={r.key} className="flex items-center gap-1.5 text-ps-body">
            <input type="checkbox" checked={chosen.includes(r.key)} onChange={(e) => change(() => setChosen(e.target.checked ? [...chosen, r.key] : chosen.filter((k) => k !== r.key)))} /> {r.name}
          </label>
        ))}
      </fieldset>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Field label="Correct it in" size="sm"><Select size="sm" value={period} onChange={(e) => change(() => { setPeriod(e.target.value); setDay(dayToOffer(e.target.value, todayIstISO())); })}>
          {later.map((p) => <option key={p} value={p}>{gstPeriodLabel(p)}</option>)}
        </Select></Field>
        <Field label="Date of the correction" size="sm"><DateInput id={`isd-right-dated-${line.id}`} aria-label="Date of the correction" value={day} onChange={setDay} notAfter={todayIstISO()} onStateChange={dates.watch("day", "Date of the correction", { afterMax: true })} className="w-full rounded-lg border border-ps-border px-2.5 py-[7px] text-xs" /></Field>
      </div>
      {seen && (moves === 0
        ? <p className="text-ps-body">It already went to those offices in those shares, so there is nothing to change.</p>
        : <div className="space-y-1"><Moves title="A credit note to" shares={seen.take_back} /><Moves title="An invoice to" shares={seen.give} /></div>)}
      {refusal && <p role="alert" className="text-state-problem">{refusal}</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant={seen ? "outline" : "default"} flight={flight} onClick={() => send(false)}>See what changes</Button>
        {seen && moves > 0 && <Button size="sm" flight={flight} onClick={() => send(true)}>Issue the correction</Button>}
        <Button size="sm" variant="outline" onClick={onClose}>Cancel</Button>
      </div>
    </div>
  );
}
