"use client";

/** FORM GSTR-6 laid out from the month's documents, to be keyed on the portal, and the record of the one the CA filed there (POST-B-102). Nothing here is sent to any portal. */
import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input } from "@/components/ui/field";
import type { Gstr6Part } from "@/components/gst/Gstr6Panel";
import { failureSentence } from "@/lib/api/failureSentence";
import { isdApi, type Given, type Gstr6, type Heads, type Received } from "@/lib/api/isd";
import { arrayOrEmpty } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { headsTotal } from "@/lib/gst/isdMonth";
import { formatPaise } from "@/lib/money/format";

const NOT_RECORDED = "The filing was not recorded.";
const HEADS = ["igst_paise", "cgst_paise", "sgst_paise", "cess_paise"] as const;

function HeadCells({ row }: { row: Heads }) {
  return <>{HEADS.map((h) => <td key={h} className="px-2 py-1.5 text-right tabular-nums">{formatPaise(row[h])}</td>)}</>;
}

function Table({ title, first, rows }: { title: string; first: string; rows: { key: string; what: React.ReactNode; heads: Heads }[] }) {
  if (rows.length === 0) return null;
  return (
    <div className="space-y-1">
      <p className="text-xs font-medium text-ps-ink">{title}</p>
      <div className="overflow-x-auto rounded-lg border border-ps-border">
        <table className="w-full text-xs">
          <thead><tr className="bg-ps-bg text-left text-ps-label">
            <th scope="col" className="px-2 py-1.5 font-semibold">{first}</th>
            {["Integrated", "Central", "State or UT", "Cess"].map((h) => <th key={h} scope="col" className="px-2 py-1.5 text-right font-semibold">{h}</th>)}
          </tr></thead>
          <tbody className="divide-y divide-ps-border">{rows.map((r) => <tr key={r.key} className="align-top"><td className="px-2 py-1.5 text-ps-body">{r.what}</td><HeadCells row={r.heads} /></tr>)}</tbody>
        </table>
      </div>
    </div>
  );
}

const received = (rows: Received[]) => arrayOrEmpty<Received>(rows).map((r, i) => ({
  key: `${r.number}-${i}`, heads: r,
  what: <>{r.supplier_gstin || "No GSTIN"}, {r.number}, {formatDate(r.dated)}<span className="block text-2xs text-ps-label">{r.note ? `${r.note}. ` : ""}Value {formatPaise(r.value_paise)}, taxable {formatPaise(r.taxable_paise)}{r.why ? `. ${r.why}` : ""}</span></>,
}));
const given = (rows: Given[]) => arrayOrEmpty<Given>(rows).map((r, i) => ({
  key: `${r.recipient}-${i}`, heads: r,
  what: <>{r.recipient}, {r.name}<span className="block text-2xs text-ps-label">{r.credit_note_no ? `Credit note ${r.credit_note_no}, ${formatDate(r.credit_note_date)}, on ` : ""}{r.invoice_no}, {formatDate(r.invoice_date)}</span></>,
}));

function Tables({ form }: { form: Gstr6 }) {
  const { total, eligible, ineligible } = form.table_4;
  return (
    <div className="space-y-4">
      <Table title="Table 3. Received for distribution" first="Supplier and invoice" rows={received(form.table_3)} />
      <Table title="Table 4. Credit to distribute" first="Credit" rows={[{ key: "t", what: "Total", heads: total }, { key: "e", what: "Eligible", heads: eligible }, { key: "i", what: "Ineligible", heads: ineligible }]} />
      <Table title="Table 5A. Distributed, eligible" first="Recipient and document" rows={given(form.table_5a)} />
      <Table title="Table 5B. Distributed, ineligible" first="Recipient and document" rows={given(form.table_5b)} />
      <Table title="Table 6A. Corrections to an earlier Table 3" first="Supplier and invoice" rows={received(form.table_6a)} />
      <Table title="Table 6B. Suppliers' notes" first="Supplier and note" rows={received(form.table_6b)} />
      <Table title="Table 8A. Distribution of Table 6, eligible" first="Recipient and document" rows={given(form.table_8a)} />
      <Table title="Table 8B. Distribution of Table 6, ineligible" first="Recipient and document" rows={given(form.table_8b)} />
      <Table title="Table 9A. Sent to the wrong recipient, put right, eligible" first="Recipient and document" rows={given(form.table_9a)} />
      <Table title="Table 9B. Sent to the wrong recipient, put right, ineligible" first="Recipient and document" rows={given(form.table_9b)} />
      <p className={form.agrees ? "text-xs text-ps-label" : "text-xs text-state-problem"}>
        {form.agrees ? `Credit to distribute and credit distributed agree: ${formatPaise(headsTotal(form.distributed))}.` : `Credit to distribute and credit distributed differ by ${formatPaise(form.difference_paise)}. The portal does not take the return like this.`}
      </p>
      {arrayOrEmpty<string>(form.notes).map((n) => <p key={n} className="max-w-prose text-xs text-ps-label">{n}</p>)}
    </div>
  );
}

export function Gstr6Return({ clientId, month, onDone, onProblem, mayFile }: Gstr6Part & { mayFile: boolean }) {
  const [open, setOpen] = useState(false);
  const [arn, setArn] = useState("");
  const [on, setOn] = useState("");
  const [refusal, setRefusal] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const here = { client_id: clientId, gstin: month.gstin, period: month.period };
  const ended = month.last_day < todayIstISO();

  async function record() {
    setRefusal(null);
    if (!arn.trim()) { setRefusal("Enter the acknowledgement number (ARN) the portal gave."); return; }
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (!on) { setRefusal("Enter the day it was filed on the portal."); return; }
    try {
      const res = await isdApi.filed({ ...here, arn: arn.trim(), filed_on: on });
      if (!res.success || !res.data) { setRefusal(res.error ?? NOT_RECORDED); return; }
      setArn(""); setOn("");
      await onDone([`The GSTR-6 of ${res.data.month} is recorded as filed. Each office's credit is now in its own GSTR-3B.`, res.data.too_late_for, res.data.obligation && !res.data.obligation.closed ? res.data.obligation.message : null].filter(Boolean).join(" "));
    } catch (e) { setRefusal(failureSentence(e, NOT_RECORDED, "write")); }
  }

  async function takeBack() {
    if (!(await confirmDialog({ title: `Take off the filing of ${month.month}?`, message: "Only where it was recorded by mistake. What the month sent out stays, and its credit leaves the offices' returns until the filing is recorded again.", confirmLabel: "Take it off" }))) return;
    onProblem(null);
    try {
      const res = await isdApi.takeBackFiled(here);
      if (!res.success) { onProblem(res.error ?? "The record was not changed."); return; }
      await onDone(`The GSTR-6 of ${month.month} is no longer recorded as filed.`);
    } catch (e) { onProblem(failureSentence(e, "The record was not changed.", "write")); }
  }

  return (
    <section aria-label="The return" className="space-y-2">
      <h4 className="text-xs font-semibold text-ps-ink">4. The return</h4>
      <Button variant="link" size="sm" className="px-0" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />} {open ? "Close the tables" : "Open its tables, to key on the portal"}</Button>
      {open && <Tables form={month.return} />}
      {month.filed ? (mayFile && <div><Button variant="link" size="sm" flight={flight} className="px-0" onClick={takeBack}>It was recorded by mistake</Button></div>) : !ended ? (
        <p className="text-xs text-ps-label">{month.month} has not ended, so its return cannot be filed yet.</p>
      ) : mayFile ? (
        <div className="space-y-2">
          {month.documents.length === 0 && <p className="max-w-prose text-xs text-ps-label">Nothing was sent out in {month.month}. A return with nothing in it is still due.</p>}
          <div className="flex flex-wrap items-end gap-2">
            <Field label="ARN" size="sm" className="w-52"><Input size="sm" value={arn} maxLength={40} onChange={(e) => setArn(e.target.value.toUpperCase())} /></Field>
            <Field label="Filed on" size="sm" className="w-44"><DateInput id={`isd-filed-on-${month.gstin}`} aria-label="Filed on" value={on} onChange={setOn} notAfter={todayIstISO()} onStateChange={dates.watch("on", "Filed on", { afterMax: true })} className="w-full rounded-lg border border-ps-border px-2.5 py-[7px] text-xs" /></Field>
            <Button size="sm" flight={flight} onClick={record}>Record as filed</Button>
          </div>
          {refusal && <Callout tone="problem">{refusal}</Callout>}
        </div>
      ) : <p className="text-xs text-ps-label">Recording the filing needs permission to approve GST returns.</p>}
    </section>
  );
}
