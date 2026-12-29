"use client";

/** Who shares a distributor's credit, and what each turned over: Rule 39(1)(d) to (f) divides a shared service on it (POST-B-102). */
import { useState } from "react";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Field, Input, Select } from "@/components/ui/field";
import { YearPicker } from "@/components/ui/year-picker";
import type { Gstr6Part } from "@/components/gst/Gstr6Panel";
import { failureSentence } from "@/lib/api/failureSentence";
import { isdApi, type IsdRecipient } from "@/lib/api/isd";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { INDIAN_STATES } from "@/lib/constants/indianStates";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";

const NOT_SAVED = "The turnover was not saved.";
const QUARTERS = ["April to June", "July to September", "October to December", "January to March"] as const;

/** What is recorded for one recipient and one year, as the boxes show it: a blank is nobody having said. */
function boxesFor(recipient: IsdRecipient | null, year: string): { turnover: string; quarters: string[] } {
  const held = (recipient?.years ?? []).find((y) => y.financial_year === year);
  const typed = (figure: number | null | undefined) => (figure === null || figure === undefined ? "" : rupeeInputFromPaise(figure));
  return { turnover: typed(held?.turnover_paise), quarters: QUARTERS.map((_, i) => typed(held?.quarters?.[i])) };
}

export function Gstr6Recipients({ clientId, month, mayWrite, onDone, onProblem }: Gstr6Part) {
  const [editing, setEditing] = useState<IsdRecipient | "new" | null>(null);
  const { flight, pending } = useSingleFlight();
  const thisYear = month.recipients[0]?.this_year ?? "";

  async function setOperating(r: IsdRecipient) {
    const held = r.years.find((y) => y.financial_year === r.this_year);
    onProblem(null);
    try {
      const res = await isdApi.recordYear({ client_id: clientId, recipient: r.key, place: r.place, financial_year: r.this_year, turnover_paise: held?.turnover_paise ?? null,
        quarters: held?.quarters ?? [null, null, null, null], operating: !r.operating });
      if (!res.success) { onProblem(res.error ?? NOT_SAVED); return; }
      await onDone(r.operating ? `${r.name} no longer shares what everyone used in ${r.this_year}.` : `${r.name} shares what everyone used in ${r.this_year}.`);
    } catch (e) { onProblem(failureSentence(e, NOT_SAVED, "write")); }
  }

  async function remove(r: IsdRecipient) {
    if (!(await confirmDialog({ title: `Remove ${r.place ?? r.name}?`, message: "Only for one recorded by mistake. What is recorded of its turnover goes with it.", confirmLabel: "Remove" }))) return;
    onProblem(null);
    try {
      const res = await isdApi.removePlace(clientId, r.key);
      if (!res.success) { onProblem(res.error ?? "It was not removed."); return; }
      await onDone(`${r.place ?? r.name} is removed.`);
    } catch (e) { onProblem(failureSentence(e, "It was not removed.", "write")); }
  }

  return (
    <section aria-label="Who shares the credit" className="space-y-2">
      <div className="flex items-center justify-between gap-3">
        <h4 className="text-xs font-semibold text-ps-ink">1. Who shares the credit</h4>
        {mayWrite && <Button size="sm" variant="outline" disabled={pending} onClick={() => setEditing("new")}><Plus size={13} /> An office with no GSTIN</Button>}
      </div>
      {month.recipients.length === 0 ? (
        <p className="text-xs text-ps-label">No other registration of this client can receive the credit in {month.month}. Add its registrations above.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-ps-border">
          <table className="w-full text-xs">
            <thead><tr className="bg-ps-bg text-left text-ps-label">
              <th scope="col" className="px-3 py-2 font-semibold">Recipient</th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">Turnover in {month.recipients[0].year_before.financial_year}</th>
              <th scope="col" className="px-3 py-2 font-semibold">Working in {thisYear}</th>
              <th scope="col" className="px-3 py-2 text-right font-semibold"><span className="sr-only">Change</span></th>
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              {month.recipients.map((r) => (
                <tr key={r.key}>
                  <td className="px-3 py-2 text-ps-ink">{r.name}{r.registered && <span className="ml-2 font-mono text-2xs text-ps-label">{r.key}</span>}{r.in_sez && <span className="ml-2 text-2xs text-ps-label">SEZ</span>}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{r.year_before.turnover_paise === null ? <span className="text-state-attention">Not recorded</span> : formatPaise(r.year_before.turnover_paise)}</td>
                  <td className="px-3 py-2">
                    <label className="inline-flex items-center gap-1.5 text-ps-body">
                      <input type="checkbox" checked={r.operating} disabled={!mayWrite || pending} aria-label={`${r.name} is working in ${r.this_year}`}
                        onChange={() => { void flight.run(() => setOperating(r)); }} />
                      {r.operating ? "Yes" : "No"}
                    </label>
                  </td>
                  <td className="px-3 py-2"><div className="flex justify-end gap-3">
                    {mayWrite && <Button variant="plain" size="none" className="text-2xs text-link hover:underline" onClick={() => setEditing(r)}>{r.year_before.turnover_paise === null ? "Record turnover" : "Change turnover"}</Button>}
                    {mayWrite && !r.registered && <Button variant="plain" size="none" flight={flight} className="text-2xs text-link hover:underline" onClick={() => remove(r)}>Remove</Button>}
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && (
        <TurnoverForm key={editing === "new" ? "new" : editing.key} clientId={clientId} recipient={editing === "new" ? null : editing}
          year={month.recipients[0]?.year_before.financial_year ?? ""} taken={month.recipients.filter((r) => !r.registered).map((r) => r.key)} onCancel={() => setEditing(null)}
          onSaved={async (words) => { setEditing(null); await onDone(words); }} />
      )}
    </section>
  );
}

function TurnoverForm({ clientId, recipient, year: first, taken, onCancel, onSaved }: {
  clientId: string; recipient: IsdRecipient | null; year: string; taken: string[]; onCancel: () => void; onSaved: (words: string) => Promise<void>;
}) {
  const [year, setYear] = useState(first);
  const [boxes, setBoxes] = useState(() => boxesFor(recipient, first));
  const [state, setState] = useState("");
  const [place, setPlace] = useState("");
  const [byQuarter, setByQuarter] = useState(() => boxesFor(recipient, first).quarters.some(Boolean));
  const [refusal, setRefusal] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const who = recipient?.name ?? (place.trim() || "this office");

  function openYear(next: string) {
    const held = boxesFor(recipient, next);
    setYear(next);
    setBoxes(held);
    if (held.quarters.some(Boolean)) setByQuarter(true);
  }

  async function save() {
    setRefusal(null);
    if (!recipient && !state) { setRefusal("Choose the State it is in."); return; }
    if (!recipient && !place.trim()) { setRefusal("Give it a name you know it by, for example Pune office."); return; }
    const typed: TypedBox[] = [["Turnover in the year", boxes.turnover], ...QUARTERS.map((q, i): TypedBox => [q, boxes.quarters[i]])];
    const unread = unreadableBoxesSentence(typed.filter(([, text]) => text.trim()));
    if (unread) { setRefusal(unread); return; }
    const figure = (text: string) => (text.trim() ? paiseFromRupeeInput(text) : null);
    try {
      const res = await isdApi.recordYear({
        client_id: clientId, recipient: recipient?.key ?? state, place: recipient ? recipient.place : place.trim(), financial_year: year, turnover_paise: figure(boxes.turnover),
        quarters: boxes.quarters.map(figure), operating: recipient && year === recipient.this_year ? recipient.operating : true,
      });
      if (!res.success) { setRefusal(res.error ?? NOT_SAVED); return; }
      await onSaved(`The turnover of ${who} in ${year} is recorded.`);
    } catch (e) { setRefusal(failureSentence(e, NOT_SAVED, "write")); }
  }

  return (
    <div className="space-y-3 rounded-lg border border-ps-border bg-ps-bg p-3" role="group" aria-label={`Turnover of ${who}`}>
      <p className="text-xs font-medium text-ps-ink">{recipient ? recipient.name : "An office with no GSTIN"}</p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        {!recipient && (
          <>
            <Field label="State" size="sm"><Select size="sm" value={state} onChange={(e) => setState(e.target.value)}>
              <option value="">Choose…</option>
              {INDIAN_STATES.filter((s) => !taken.includes(s.code)).map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
            </Select></Field>
            <Field label="Its name" size="sm"><Input size="sm" value={place} maxLength={80} onChange={(e) => setPlace(e.target.value)} /></Field>
          </>
        )}
        <YearPicker kind="fy" size="sm" label="Financial year" value={year} onChange={openYear} count={4} />
        <Field label="Turnover in the State (₹)" size="sm" hint="Taxable, exempt and exports, without tax">
          <Input size="sm" inputMode="decimal" className="text-right" value={boxes.turnover} onChange={(e) => setBoxes({ ...boxes, turnover: e.target.value })} />
        </Field>
      </div>
      {byQuarter ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          {QUARTERS.map((q, i) => (
            <Field key={q} label={`${q} (₹)`} size="sm">
              <Input size="sm" inputMode="decimal" className="text-right" value={boxes.quarters[i]} onChange={(e) => setBoxes({ ...boxes, quarters: boxes.quarters.map((v, at) => (at === i ? e.target.value : v)) })} />
            </Field>
          ))}
        </div>
      ) : <Button variant="link" size="sm" className="px-0" onClick={() => setByQuarter(true)}>Quarter by quarter, for a year in which somebody had none</Button>}
      {refusal && <p role="alert" className="text-xs text-state-problem">{refusal}</p>}
      <div className="flex gap-2">
        <Button size="sm" flight={flight} onClick={save}>Save</Button>
        <Button size="sm" variant="outline" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}
