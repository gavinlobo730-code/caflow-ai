"use client";

/**
 * The bills nobody has answered for (CGST Act section 51, POST-B-102). Tax is due where the CONTRACT is over the limit, and no bill says what its contract is worth, so a person says it for each:
 * deduct, or none is due and why. Several are answered at once.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import type { Gstr7Part } from "@/components/gst/Gstr7Panel";
import { failureSentence } from "@/lib/api/failureSentence";
import { gstTdsApi, type BillToLookAt } from "@/lib/api/gstTds";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { dayToOffer, headsInWords } from "@/lib/gst/isdMonth";
import { formatPaise, formatWhole } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { useList, useShownSelection } from "@/lib/table/useList";

const NOT_DEDUCTED = "Nothing was deducted.";
const NOT_SAVED = "The answer was not saved.";
type Doing = "deduct" | "not-due" | null;

export function Gstr7Bills(part: Gstr7Part) {
  const { clientId, month, mayWrite, onDone, onProblem } = part;
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [withNoCode, setWithNoCode] = useState(false);
  const [doing, setDoing] = useState<Doing>(null);
  const [answered, setAnswered] = useState(false);
  const { flight } = useSingleFlight();
  const noCode = new Set(month.no_code.map((b) => b.id));
  const rows = withNoCode ? [...month.bills, ...month.no_code] : month.bills;
  const list = useList(rows, { bill: (b) => `${b.number} ${b.supplier}`, dated: (b) => b.dated, value: (b) => b.left_paise, tax: (b) => b.tax.igst_paise + b.tax.cgst_paise + b.tax.sgst_paise });
  useShownSelection(list.rows.map((b) => b.id), setTicked);
  const chosen = list.rows.filter((b) => ticked.has(b.id));
  const tick = (ids: string[], on: boolean) => setTicked((was) => { const next = new Set(was); for (const id of ids) { if (on) next.add(id); else next.delete(id); } return next; });
  const limit = formatWhole(month.limit_paise);

  async function askAgain(id: string, number: string) {
    onProblem(null);
    try {
      const res = await gstTdsApi.askAgain(clientId, id);
      if (!res.success) { onProblem(res.error ?? NOT_SAVED); return; }
      await onDone(`${number} waits for an answer again.`);
    } catch (e) { onProblem(failureSentence(e, NOT_SAVED, "write")); }
  }

  return (
    <section aria-label="Bills to look at" className="space-y-2">
      <h4 className="text-xs font-semibold text-ps-ink">1. Bills nobody has answered for</h4>
      <p className="max-w-prose text-xs text-ps-label">Tax is due where the contract is worth more than {limit} without the tax. A bill does not say what its contract is worth, so you say it: deduct, or say none is due.</p>
      {rows.length === 0 ? <p className="text-xs text-ps-body">No bill up to {formatDate(month.last_day)} waits for an answer.</p> : (
        <div className="overflow-x-auto rounded-lg border border-ps-border">
          <ListSearch list={list} label="Search the bills with no answer" of={clientId} />
          <table className="w-full text-xs">
            <thead><tr className="bg-ps-bg text-left text-ps-label">
              {mayWrite && <th scope="col" className="w-8 px-3 py-2"><input type="checkbox" aria-label="Choose every bill shown" checked={list.rows.length > 0 && chosen.length === list.rows.length}
                onChange={(e) => tick(list.rows.map((b) => b.id), e.target.checked)} /></th>}
              <SortTh list={list} by="bill" className="px-3 py-2 text-left font-semibold">Bill</SortTh><SortTh list={list} by="dated" className="px-3 py-2 text-left font-semibold">Dated</SortTh>
              <SortTh list={list} by="value" className="px-3 py-2 text-right font-semibold">Without tax</SortTh><SortTh list={list} by="tax" className="px-3 py-2 text-left font-semibold">Tax to deduct</SortTh>
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((b) => <BillRow key={b.id} bill={b} silent={noCode.has(b.id)} earlier={b.dated < month.first_day} limit={limit} ticked={mayWrite ? ticked.has(b.id) : null} onTick={(on) => tick([b.id], on)} />)}
              <NoMatchRow list={list} span={mayWrite ? 5 : 4} />
            </tbody>
          </table>
        </div>
      )}
      {month.bills_in_all > month.bills.length && <p className="text-xs text-ps-label">The oldest {month.bills.length} of {month.bills_in_all} are shown. Answer for these and the rest follow.</p>}
      {month.no_code_in_all > 0 && (
        <p className="max-w-prose text-xs text-state-attention">
          {month.no_code_in_all} more {month.no_code_in_all === 1 ? "bill has" : "bills have"} no HSN code on a line, so whether {month.no_code_in_all === 1 ? "it is" : "they are"} for metal scrap is not known.{" "}
          <Button variant="plain" size="none" className="text-xs text-link hover:underline" aria-expanded={withNoCode} onClick={() => setWithNoCode(!withNoCode)}>{withNoCode ? "Leave them out" : "Show them too"}</Button>
        </p>
      )}
      {month.no_gstin > 0 && (
        <p className="max-w-prose text-xs text-state-attention">
          {month.no_gstin} {month.no_gstin === 1 ? "bill" : "bills"} of {month.month} {month.no_gstin === 1 ? "bears" : "bear"} GST and the supplier has no GSTIN recorded, so {month.no_gstin === 1 ? "it is" : "they are"} not asked about. Record it on the supplier.
        </p>
      )}
      {mayWrite && chosen.length > 0 && doing === null && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-ps-body">{chosen.length} chosen</span>
          {!month.filed && <Button size="sm" onClick={() => setDoing("deduct")}>Deduct the tax</Button>}
          <Button size="sm" variant="outline" onClick={() => setDoing("not-due")}>No tax is due</Button>
        </div>
      )}
      {month.filed && chosen.length > 0 && doing === null && <p className="text-xs text-ps-label">{month.month} is filed. To deduct from what is left, open a later month.</p>}
      {chosen.length > 0 && doing === "deduct" && <DeductForm key={chosen.map((b) => b.id).join()} part={part} bills={chosen} onClose={() => setDoing(null)} />}
      {chosen.length > 0 && doing === "not-due" && <NotDueForm part={part} bills={chosen} onClose={() => setDoing(null)} />}
      {month.not_due.length > 0 && (
        <div className="space-y-1">
          <Button variant="link" size="sm" className="px-0" aria-expanded={answered} onClick={() => setAnswered(!answered)}>
            {answered ? "Close" : `${month.not_due.length} ${month.not_due.length === 1 ? "bill" : "bills"} of ${month.month} where none is due`}
          </Button>
          {answered && month.not_due.map((n) => (
            <p key={n.bill_id} className="max-w-prose text-xs text-ps-body">
              {n.number}, {n.supplier}: {n.words}{n.note ? ` (${n.note})` : ""}.{" "}
              {mayWrite && <Button variant="plain" size="none" flight={flight} className="text-xs text-link hover:underline" aria-label={`Ask about ${n.number} again`} onClick={() => askAgain(n.bill_id, n.number)}>Ask again</Button>}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}

function BillRow({ bill, silent, earlier, limit, ticked, onTick }: { bill: BillToLookAt; silent: boolean; earlier: boolean; limit: string; ticked: boolean | null; onTick: (on: boolean) => void }) {
  return (
    <tr className="align-top">
      {ticked !== null && <td className="px-3 py-2"><input type="checkbox" aria-label={`Choose ${bill.number} of ${bill.supplier}`} checked={ticked} onChange={(e) => onTick(e.target.checked)} /></td>}
      <td className="min-w-52 px-3 py-2">
        <span className="text-ps-ink">{bill.number}</span><span className="block text-ps-label">{bill.supplier}</span>
        {silent && <span className="block text-2xs text-state-attention">No HSN code on a line</span>}
        {bill.unsure && !silent && <span className="block text-2xs text-state-attention">Its HSN code covers more than scrap</span>}
        {bill.note && <span className="mt-1 block max-w-prose text-2xs text-state-attention">{bill.note}</span>}
      </td>
      <td className="whitespace-nowrap px-3 py-2 text-ps-body">{formatDate(bill.dated)}{earlier && <span className="block text-2xs text-state-attention">From an earlier month</span>}</td>
      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-ps-body">
        {formatPaise(bill.left_paise)}{bill.in_part && <span className="block text-2xs text-ps-label">left of {formatPaise(bill.liable_paise)}</span>}
      </td>
      <td className="px-3 py-2 text-ps-body">{headsInWords(bill.tax)}{bill.over_the_limit && <span className="block text-2xs text-ps-label">Over {limit} by itself</span>}</td>
    </tr>
  );
}

function DeductForm({ part, bills, onClose }: { part: Gstr7Part; bills: BillToLookAt[]; onClose: () => void }) {
  const { clientId, month, onDone } = part;
  const one = bills.length === 1 ? bills[0] : null;
  const latest = bills.map((b) => b.dated).sort().at(-1) ?? month.first_day;
  const offered = dayToOffer(month.period, todayIstISO());
  const [day, setDay] = useState(offered < latest ? latest : offered);
  const [amount, setAmount] = useState(one ? rupeeInputFromPaise(one.left_paise) : "");
  const [refusal, setRefusal] = useState<string | null>(null);
  const [at, setAt] = useState<number | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();

  async function save() {
    setRefusal(null);
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (!day) { setRefusal("Enter the day the tax was deducted."); return; }
    const part_ = one ? paiseFromRupeeInput(amount) : null;
    if (one && part_ === null) { setRefusal("From how much of it: enter an amount in rupees."); return; }
    let done = 0, tax = 0;
    const left: string[] = [];
    for (const [i, b] of bills.entries()) {
      if (!one) setAt(i + 1);
      try {
        const res = await gstTdsApi.fromBill({ client_id: clientId, gstin: month.gstin, purchase_bill_id: b.id, deducted_on: day, ...(one ? { liable_paise: part_ } : {}) });
        if (!res.success || !res.data) left.push(res.error ?? `${b.number}: ${NOT_DEDUCTED}`);
        else { done += 1; tax += res.data.tax_paise; }
      } catch (e) { left.push(`${b.number}: ${failureSentence(e, NOT_DEDUCTED, "write")}`); }
    }
    setAt(null);
    if (done === 0) { setRefusal(left.join(" ")); return; }
    onClose();
    await onDone(`${formatPaise(tax)} deducted from ${one ? one.number : `${done} ${done === 1 ? "bill" : "bills"}`}. Each supplier is owed that much less.`, left.length ? `Not deducted from: ${left.join(" ")}` : undefined);
  }

  return (
    <div role="group" aria-label="Deduct the tax" className="space-y-2 rounded-lg border border-ps-border bg-ps-bg p-3 text-xs">
      <p className="text-ps-ink">{one ? `Deduct from ${one.number}, ${one.supplier}` : `Deduct from ${bills.length} bills`}</p>
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Deducted on" size="sm" className="w-44">
          <DateInput id={`gst-tds-deducted-on-${month.gstin}`} aria-label="Deducted on" size="sm" value={day} onChange={setDay} notAfter={todayIstISO()} onStateChange={dates.watch("day", "Deducted on", { afterMax: true })} />
        </Field>
        {one && <Field label="From how much of it, without tax (₹)" size="sm" className="w-60"><Input size="sm" inputMode="decimal" className="text-right" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>}
        <Button size="sm" flight={flight} onClick={save}>Deduct</Button>
        <Button size="sm" variant="outline" disabled={at !== null} onClick={onClose}>Cancel</Button>
      </div>
      <p className="max-w-prose text-ps-label">The day is when the supplier was paid or credited. It decides which month&apos;s return the tax is in.</p>
      {at !== null && <p role="status" className="text-ps-body">Deducting {at} of {bills.length}…</p>}
      {refusal && <Callout tone="problem">{refusal}</Callout>}
    </div>
  );
}

function NotDueForm({ part, bills, onClose }: { part: Gstr7Part; bills: BillToLookAt[]; onClose: () => void }) {
  const { clientId, month, onDone } = part;
  const [chosen, setChosen] = useState("");
  const reason = month.reasons.find((r) => r.value === chosen)?.value;
  const [note, setNote] = useState("");
  const [refusal, setRefusal] = useState<string | null>(null);
  const { flight } = useSingleFlight();

  async function save() {
    setRefusal(null);
    if (!reason) { setRefusal("Choose why no tax is due."); return; }
    try {
      const res = await gstTdsApi.notDue({ client_id: clientId, gstin: month.gstin, purchase_bill_ids: bills.map((b) => b.id), reason, note: note.trim() || null });
      if (!res.success) { setRefusal(res.error ?? NOT_SAVED); return; }
      onClose();
      await onDone(`${bills.length === 1 ? bills[0].number : `${bills.length} bills`}: no tax is due.`);
    } catch (e) { setRefusal(failureSentence(e, NOT_SAVED, "write")); }
  }

  return (
    <div role="group" aria-label="No tax is due" className="space-y-2 rounded-lg border border-ps-border bg-ps-bg p-3 text-xs">
      <p className="text-ps-ink">{bills.length === 1 ? `No tax is due on ${bills[0].number}, ${bills[0].supplier}` : `No tax is due on these ${bills.length} bills`}</p>
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Why" size="sm" className="w-full sm:w-96"><Select size="sm" value={chosen} onChange={(e) => setChosen(e.target.value)}>
          <option value="">Choose a reason</option>{month.reasons.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
        </Select></Field>
        <Field label="Note" size="sm" className="w-full sm:w-72"><Input size="sm" maxLength={400} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <Button size="sm" flight={flight} onClick={save}>Save</Button>
        <Button size="sm" variant="outline" onClick={onClose}>Cancel</Button>
      </div>
      {refusal && <Callout tone="problem">{refusal}</Callout>}
    </div>
  );
}
