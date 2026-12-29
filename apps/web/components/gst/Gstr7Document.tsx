"use client";

/** A supplier's document typed in: one tax is deducted from that is not a bill of these books, or a row of an earlier month's return said again as it should have been (POST-B-102). */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { useJournalParties } from "@/components/journal/LineParty";
import { VendorLookup } from "@/components/lookups/VendorLookup";
import type { Gstr7Part } from "@/components/gst/Gstr7Panel";
import type { ApiResp } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { gstTdsApi, type Correctable, type Deducted } from "@/lib/api/gstTds";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { dayToOffer } from "@/lib/gst/isdMonth";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise, unreadableBoxesSentence } from "@/lib/money/rupeeInput";

const NOT_SAVED = "It was not saved.";

export function Gstr7Document({ part, correct, onClose }: { part: Gstr7Part; correct?: Correctable; onClose: () => void }) {
  const { clientId, month, onDone } = part;
  const { parties, recent, problem } = useJournalParties(clientId, "vendor", true);
  const [form, setForm] = useState({
    vendor: correct?.vendor_id ?? "", number: correct?.number ?? "", value: correct ? rupeeInputFromPaise(correct.value_paise ?? 0) : "", integrated: correct?.inter_state ? "yes" : "no",
    liable: correct ? rupeeInputFromPaise(correct.liable_paise) : "",
  });
  const [dated, setDated] = useState(correct?.dated ?? "");
  const [day, setDay] = useState(() => dayToOffer(month.period, todayIstISO()));
  const [refusal, setRefusal] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const verb = correct ? "Corrected" : "Deducted";
  const id = `gst-tds-${correct ? correct.ids[0] : "typed"}-${month.gstin}`;
  const set = (field: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [field]: e.target.value });

  async function save() {
    setRefusal(null);
    if (!form.vendor || !form.number.trim()) { setRefusal("Choose the supplier and enter the document's number."); return; }
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (!dated || !day) { setRefusal("Enter the document's date and the day the tax was deducted."); return; }
    const unread = unreadableBoxesSentence([["Value with tax", form.value, "amount"], ["Amount tax is deducted from", form.liable, "amount"]]);
    if (unread) { setRefusal(unread); return; }
    const value = paiseFromRupeeInput(form.value), liable = paiseFromRupeeInput(form.liable);
    if (value === null || liable === null) { setRefusal("Enter the document's value and the amount tax is deducted from."); return; }
    const body = { client_id: clientId, gstin: month.gstin, vendor_id: form.vendor, document_no: form.number.trim(), document_date: dated, document_value_paise: value, inter_state: form.integrated === "yes",
      deducted_on: day, liable_paise: liable };
    try {
      const res: ApiResp<Deducted> = correct ? await gstTdsApi.correct({ ...body, replaces: correct.ids }) : await gstTdsApi.fromDocument(body);
      if (!res.success || !res.data) { setRefusal(res.error ?? NOT_SAVED); return; }
      onClose();
      await onDone(correct ? `${res.data.number} of ${correct.month_named} is said again in Table 4: tax ${formatPaise(res.data.tax_paise)}.` : `${formatPaise(res.data.tax_paise)} deducted from ${res.data.supplier} on ${res.data.number}.`);
    } catch (e) { setRefusal(failureSentence(e, NOT_SAVED, "write")); }
  }

  return (
    <div role="group" aria-label={correct ? `Correct ${correct.number} of ${correct.month_named}` : "A document not in the books"} className="space-y-3 rounded-lg border border-ps-border bg-ps-bg p-3 text-xs">
      <p className="max-w-prose text-ps-body">
        {correct ? `Say the whole row as it should have been in ${correct.month_named}, not the difference. An amount of 0 takes it away. It goes in Table 4 of ${month.month}.`
          : "For an advance, or a bill of the client's old books. A bill that is in the books is deducted from in the list above."}
      </p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Field label="Supplier" size="sm"><VendorLookup vendors={parties} recent={recent} value={form.vendor} onChange={(v) => setForm({ ...form, vendor: v })} size="sm" ariaLabel="Supplier" /></Field>
        <Field label="Document number" size="sm"><Input size="sm" maxLength={40} value={form.number} onChange={set("number")} /></Field>
        <Field label="Document date" size="sm"><DateInput id={`${id}-dated`} aria-label="Document date" className="w-full rounded-lg border border-ps-border bg-white px-2.5 py-[7px] text-xs" value={dated} onChange={setDated} notAfter={todayIstISO()} onStateChange={dates.watch("dated", "Document date", { afterMax: true })} /></Field>
        <Field label="Value with tax (₹)" size="sm"><Input size="sm" inputMode="decimal" className="text-right" value={form.value} onChange={set("value")} /></Field>
        <Field label="Amount tax is deducted from, without tax (₹)" size="sm"><Input size="sm" inputMode="decimal" className="text-right" value={form.liable} onChange={set("liable")} /></Field>
        <Field label="GST on it" size="sm"><Select size="sm" value={form.integrated} onChange={set("integrated")}><option value="no">Central and State tax</option><option value="yes">Integrated tax</option></Select></Field>
        <Field label={`${verb} on`} size="sm"><DateInput id={`${id}-day`} aria-label={`${verb} on`} className="w-full rounded-lg border border-ps-border bg-white px-2.5 py-[7px] text-xs" value={day} onChange={setDay} notAfter={todayIstISO()} onStateChange={dates.watch("day", `${verb} on`, { afterMax: true })} /></Field>
      </div>
      {problem && <p className="text-state-problem">{problem}</p>}
      {refusal && <Callout tone="problem">{refusal}</Callout>}
      <div className="flex gap-2"><Button size="sm" flight={flight} onClick={save}>{correct ? "Save the correction" : "Deduct"}</Button><Button size="sm" variant="outline" onClick={onClose}>Cancel</Button></div>
    </div>
  );
}
