"use client";

/** FORM GSTR-7 laid out from the month's deductions, to be keyed on the portal, and the record of the one the CA filed there (POST-B-102). Nothing here is sent to any portal. */
import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input } from "@/components/ui/field";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { Gstr7Document } from "@/components/gst/Gstr7Document";
import type { Gstr7Part } from "@/components/gst/Gstr7Panel";
import { failureSentence } from "@/lib/api/failureSentence";
import { gstTdsApi, type Correctable, type Gstr7, type Gstr7Month, type Gstr7Row } from "@/lib/api/gstTds";
import { arrayOrEmpty } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { headsInWords } from "@/lib/gst/isdMonth";
import { formatPaise } from "@/lib/money/format";
import { useList } from "@/lib/table/useList";

const NOT_RECORDED = "The filing was not recorded.";
const NOT_CHANGED = "The record was not changed.";
const FIGURES = [["liable_paise", "Amount"], ["igst_paise", "Integrated"], ["cgst_paise", "Central"], ["sgst_paise", "State or UT"]] as const;

function RowOf({ row, was }: { row: Gstr7Row; was?: Gstr7Row }) {
  return (
    <tr className="align-top">
      <td className="px-2 py-1.5 text-ps-body">
        <span className="font-mono">{row.gstin}</span>, {row.name}
        {row.number && <span className="block text-2xs text-ps-label">{row.number}, {formatDate(row.dated)}, value {formatPaise(row.value_paise ?? 0)}</span>}
        {was && <span className="block text-2xs text-ps-label">Declared before: {was.gstin === row.gstin ? "" : `${was.gstin}, `}{was.number && was.number !== row.number ? `${was.number}, ` : ""}{formatPaise(was.liable_paise)}, {headsInWords(was) || "no tax"}</span>}
      </td>
      {FIGURES.map(([k]) => <td key={k} className="whitespace-nowrap px-2 py-1.5 text-right tabular-nums">{formatPaise(row[k])}</td>)}
    </tr>
  );
}

function Table({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <p className="text-xs font-medium text-ps-ink">{title}</p>
      <div className="overflow-x-auto rounded-lg border border-ps-border">
        <table className="w-full text-xs">
          <thead><tr className="bg-ps-bg text-left text-ps-label">
            <th scope="col" className="px-2 py-1.5 font-semibold">Supplier</th>{FIGURES.map(([k, name]) => <th key={k} scope="col" className="px-2 py-1.5 text-right font-semibold">{name}</th>)}
          </tr></thead>
          <tbody className="divide-y divide-ps-border">{children}</tbody>
        </table>
      </div>
    </div>
  );
}

function Tables({ form }: { form: Gstr7 }) {
  const three = arrayOrEmpty<Gstr7["table_3"][number]>(form.table_3), four = arrayOrEmpty<Gstr7["table_4"][number]>(form.table_4);
  return (
    <div className="space-y-4">
      {three.length > 0 && (
        <Table title="Table 3. Tax deducted">
          {three.map((r) => <RowOf key={r.ids.join()} row={r} />)}
          <tr className="font-medium"><td className="px-2 py-1.5 text-ps-ink">Total</td>{FIGURES.map(([k]) => <td key={k} className="whitespace-nowrap px-2 py-1.5 text-right tabular-nums text-ps-ink">{formatPaise(form[k])}</td>)}</tr>
        </Table>
      )}
      {three.length > 0 && !form.by_invoice && <p className="text-xs text-ps-label">One row for each supplier: the portal takes one for each invoice from September 2025.</p>}
      {four.length > 0 && <Table title="Table 4. Rows of an earlier return, said again">{four.map((r) => <RowOf key={r.ids.join()} row={r} was={r.was} />)}</Table>}
      {arrayOrEmpty<string>(form.refusals).length > 0 && <Callout tone="problem">The portal would not take this as it is. {form.refusals.join(" ")}</Callout>}
    </div>
  );
}

function WhatItOwes({ month }: { month: Gstr7Month }) {
  const { return: form } = month;
  const nothing = form.table_3.length === 0 && form.table_4.length === 0;
  const late = form.late;
  return (
    <div className="max-w-prose space-y-1 text-xs text-ps-body">
      {nothing ? (
        <p>Nothing was deducted in {month.month}. {month.owed_though_nil ? `A return with nothing in it is still owed, by ${formatDate(month.due_on)}.` : "A month before November 2024 with nothing deducted needs no return."}</p>
      ) : (
        <p>
          Tax to pay with it: {formatPaise(form.tax_paise)}{form.added_paise > 0 ? `, and ${formatPaise(form.added_paise)} that Table 4 adds` : ""}, by {formatDate(month.due_on)}.
          {form.lowered_paise > 0 ? ` Table 4 takes ${formatPaise(form.lowered_paise)} off what was declared before. GSTN's manual does not say what the portal does with it, so read the amount to pay there.` : ""}
        </p>
      )}
      {month.not_filed_before.length > 0 && <p className="text-state-attention">Not recorded as filed: {month.not_filed_before.join(", ")}. The portal takes these returns in the order of their months.</p>}
      {late && (
        <p className="text-state-attention">
          {late.days > 0 ? `${month.filed ? "Filed" : "If filed"} on ${formatDate(late.on)} it is ${late.days} ${late.days === 1 ? "day" : "days"} late: ` : `To ${formatDate(late.on)}, on the tax Table 4 adds: `}
          interest {formatPaise(late.interest_paise)}{late.days > 0 && (late.fee_paise === null ? "" : `, late fee ${late.fee_paise === 0 ? "none" : formatPaise(late.fee_paise)}`)}. {arrayOrEmpty<string>(late.said).join(" ")}
        </p>
      )}
    </div>
  );
}

function EarlierRows({ part }: { part: Gstr7Part }) {
  const { month } = part;
  const [open, setOpen] = useState(false);
  const [correcting, setCorrecting] = useState<Correctable | null>(null);
  const list = useList(month.correctable, { month: (r) => r.month, supplier: (r) => `${r.name} ${r.number ?? ""} ${r.month_named}`, tax: (r) => r.tax_paise });
  if (month.correctable.length === 0) return null;
  return (
    <div className="space-y-2">
      <Button variant="link" size="sm" className="px-0" aria-expanded={open} onClick={() => { setOpen(!open); setCorrecting(null); }}>{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />} Correct a row of an earlier return</Button>
      {open && <p className="max-w-prose text-xs text-ps-label">The portal changes a row only while the supplier has not accepted it there.</p>}
      {open && (
        <div className="overflow-x-auto rounded-lg border border-ps-border">
          <ListSearch list={list} label="Search the rows of earlier returns" />
          <table className="w-full text-xs">
            <thead><tr className="bg-ps-bg text-left text-ps-label">
              <SortTh list={list} by="month" className="px-3 py-2 text-left font-semibold">Return</SortTh><SortTh list={list} by="supplier" className="px-3 py-2 text-left font-semibold">Supplier</SortTh>
              <SortTh list={list} by="tax" className="px-3 py-2 text-left font-semibold">Tax</SortTh><th scope="col" className="px-3 py-2 text-right font-semibold"><span className="sr-only">Correct it</span></th>
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((r) => (
                <tr key={r.ids.join()} className="align-top">
                  <td className="whitespace-nowrap px-3 py-2 text-ps-body">{r.month_named}</td><td className="px-3 py-2 text-ps-ink">{r.name}{r.by_invoice && <span className="block text-2xs text-ps-label">{r.number}, {formatDate(r.dated)}</span>}</td>
                  <td className="px-3 py-2 text-ps-body">{headsInWords(r) || "None"}</td>
                  <td className="px-3 py-2 text-right"><Button variant="plain" size="none" className="text-2xs text-link hover:underline" aria-label={`Correct ${r.name}, ${r.month_named}`} onClick={() => setCorrecting(r)}>Correct</Button></td>
                </tr>
              ))}
              <NoMatchRow list={list} span={4} />
            </tbody>
          </table>
        </div>
      )}
      {correcting && <Gstr7Document key={correcting.ids.join()} part={part} correct={correcting} onClose={() => setCorrecting(null)} />}
    </div>
  );
}

export function Gstr7Return(part: Gstr7Part & { mayFile: boolean }) {
  const { clientId, month, mayWrite, onDone, onProblem, mayFile } = part;
  const [open, setOpen] = useState(false);
  const [arn, setArn] = useState("");
  const [on, setOn] = useState("");
  const [refusal, setRefusal] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const here = { client_id: clientId, gstin: month.gstin, period: month.period };
  const ended = month.last_day < todayIstISO();
  const anything = month.return.table_3.length > 0 || month.return.table_4.length > 0;

  async function record() {
    setRefusal(null);
    if (!arn.trim()) { setRefusal("Enter the acknowledgement number (ARN) the portal gave."); return; }
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (!on) { setRefusal("Enter the day it was filed on the portal."); return; }
    try {
      const res = await gstTdsApi.filed({ ...here, arn: arn.trim(), filed_on: on });
      if (!res.success || !res.data) { setRefusal(res.error ?? NOT_RECORDED); return; }
      setArn(""); setOn("");
      await onDone([`The GSTR-7 of ${res.data.month} is recorded as filed.`, res.data.obligation && !res.data.obligation.closed ? res.data.obligation.message : null].filter(Boolean).join(" "));
    } catch (e) { setRefusal(failureSentence(e, NOT_RECORDED, "write")); }
  }

  async function takeBack() {
    if (!(await confirmDialog({ title: `Take off the filing of ${month.month}?`, message: "Only where it was recorded by mistake. The month opens again. Its deadline on the calendar stays marked filed.", confirmLabel: "Take it off" }))) return;
    onProblem(null);
    try {
      const res = await gstTdsApi.takeBackFiled(here);
      if (!res.success) { onProblem(res.error ?? NOT_CHANGED); return; }
      await onDone(`The GSTR-7 of ${month.month} is no longer recorded as filed.`);
    } catch (e) { onProblem(failureSentence(e, NOT_CHANGED, "write")); }
  }

  return (
    <section aria-label="The return" className="space-y-2">
      <h4 className="text-xs font-semibold text-ps-ink">3. The return</h4>
      <WhatItOwes month={month} />
      {anything && <Button variant="link" size="sm" className="px-0" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />} {open ? "Close the tables" : "Open its tables, to key on the portal"}</Button>}
      {open && anything && <Tables form={month.return} />}
      {mayWrite && !month.filed && <EarlierRows part={part} />}
      {month.filed ? (mayFile && <div><Button variant="link" size="sm" flight={flight} className="px-0" onClick={takeBack}>It was recorded by mistake</Button></div>) : !ended ? (
        <p className="text-xs text-ps-label">{month.month} has not ended, so its return cannot be filed yet.</p>
      ) : mayFile ? (
        <div className="space-y-2">
          <div className="flex flex-wrap items-end gap-2">
            <Field label="ARN" size="sm" className="w-52"><Input size="sm" value={arn} maxLength={40} onChange={(e) => setArn(e.target.value.toUpperCase())} /></Field>
            <Field label="Filed on" size="sm" className="w-44"><DateInput id={`gstr7-filed-on-${month.gstin}`} aria-label="Filed on" className="w-full rounded-lg border border-ps-border bg-white px-2.5 py-[7px] text-xs" value={on} onChange={setOn} notAfter={todayIstISO()} onStateChange={dates.watch("on", "Filed on", { afterMax: true })} /></Field>
            <Button size="sm" flight={flight} onClick={record}>Record as filed</Button>
          </div>
          {refusal && <Callout tone="problem">{refusal}</Callout>}
        </div>
      ) : <p className="text-xs text-ps-label">Recording the filing needs permission to approve GST returns.</p>}
    </section>
  );
}
