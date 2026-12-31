"use client";

/**
 * The monthly return of a non-resident taxable person, FORM GSTR-5 (POST-A-966): what the month comes to, its tables to be keyed on the GST portal, and the record of the one the CA filed there.
 *
 * Every figure, sentence and refusal is the server's (`services/gstr5_service.py`). Nothing on this panel files anything.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { Gstr5Payment, Gstr5Tables } from "@/components/gst/Gstr5Tables";
import { failureSentence } from "@/lib/api/failureSentence";
import { GSTR5_LISTS, gstr5Api, type EarlierMonth, type Gstr5Month } from "@/lib/api/gstr5";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { monthsOfTheRegistration, monthToOpenOn } from "@/lib/gst/gstr5Months";
import { gstPeriodLabel } from "@/lib/gst/period";
import { formatPaise } from "@/lib/money/format";

const NOT_READ = "The month could not be read.";
const NOT_RECORDED = "The filing was not recorded.";
const NOT_CHANGED = "The record was not changed.";
const NOT_DOWNLOADED = "The tables could not be downloaded.";

export default function Gstr5Panel({ clientId, gstin, from, to }: { clientId: string; gstin: string; from: string | null; to: string | null }) {
  const { can } = usePermissions();
  const months = monthsOfTheRegistration(todayIstISO(), from, to);
  const [period, setPeriod] = useState(() => monthToOpenOn(months, todayIstISO()));
  const [month, setMonth] = useState<Gstr5Month | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const ticket = useRef(0);

  const load = useCallback(async () => {
    const mine = ++ticket.current;
    try {
      const res = await gstr5Api.month(clientId, gstin, period);
      const got = res.success ? objectWithLists<Gstr5Month>(res.data, ...GSTR5_LISTS) : null;
      if (mine !== ticket.current) return;
      if (!got) throw new Error(res.error ?? NOT_READ);
      setMonth(got);
    } catch (e) {
      if (mine === ticket.current) setProblem(failureSentence(e, NOT_READ, "read"));
    }
  }, [clientId, gstin, period]);
  useEffect(() => { setMonth(null); setProblem(null); setSaid(null); void load(); }, [load]);

  const done = useCallback(async (words: string) => { setProblem(null); setSaid(words); await load(); }, [load]);

  return (
    <section aria-label={`GSTR-5 of ${gstin}`} className="space-y-4 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-ps-ink">GSTR-5: return of a non-resident taxable person</h3>
          <p className="mt-1 font-mono text-xs text-ps-body">{gstin}</p>
          <p className="mt-1 max-w-prose text-xs text-ps-label">One return a month, in place of GSTR-1 and GSTR-3B. Key these tables on the GST portal, then record the filing here.</p>
        </div>
        <Field label="Month" size="sm" className="w-44">
          <Select size="sm" value={period} onChange={(e) => setPeriod(e.target.value)}>{(months.includes(period) ? months : [period, ...months]).map((p) => <option key={p} value={p}>{gstPeriodLabel(p)}</option>)}</Select>
        </Field>
      </div>
      {month?.filed && <Callout tone="note">The GSTR-5 of {month.month} is recorded as filed on {formatDate(month.filed.filed_on)}, ARN {month.filed.arn}. What it said is below, and the month is closed to new entries.</Callout>}
      {said && <Callout tone="note">{said}</Callout>}
      {problem && <Callout tone="problem">{problem} {!month && <Button variant="link" size="sm" onClick={() => { setProblem(null); void load(); }}>Try again</Button>}</Callout>}
      {!month && !problem && <LoadingRegion label="Preparing the return"><SkeletonText lines={6} /></LoadingRegion>}
      {month && <TheReturn clientId={clientId} month={month} mayFile={can("gst", "approve")} onDone={done} />}
    </section>
  );
}

function TheReturn({ clientId, month, mayFile, onDone }: { clientId: string; month: Gstr5Month; mayFile: boolean; onDone: (words: string) => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const anything = [month.table_3, month.table_5, month.table_6, month.table_7a, month.table_7b, month.table_8a, month.table_8b, month.table_8c, month.table_9, month.table_10.c].some((t) => t.length > 0);

  async function download() {
    setRefusal(null);
    try { await gstr5Api.download(clientId, month.gstin, month.period); } catch (e) { setRefusal(failureSentence(e, NOT_DOWNLOADED, "read")); }
  }

  return (
    <div className="space-y-3">
      <WhatItComesTo month={month} anything={anything} />
      <Gstr5Payment month={month} />
      {month.to_put_right.length > 0 && <Callout tone="attention"><p className="font-medium">Look at these before it is filed.</p><ul className="mt-1 list-disc space-y-1 pl-4">{month.to_put_right.map((s) => <li key={s}>{s}</li>)}</ul></Callout>}
      {anything && (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="link" size="sm" className="px-0" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />} {open ? "Hide the tables" : "Show the tables"}</Button>
          <Button variant="outline" size="sm" flight={flight} onClick={download}>Download the tables (CSV)</Button>
        </div>
      )}
      {refusal && <Callout tone="problem">{refusal}</Callout>}
      {open && anything && <Gstr5Tables month={month} />}
      <NotInTheForm month={month} />
      <EarlierMonths title="Of an earlier month, and in no return yet. Add each to Table 5, 6 or 7 with its own date: none is counted above." rows={month.carry_forward} />
      <EarlierMonths title="Changed since an earlier return, and yours to decide." rows={month.needs_decision} />
      {month.notes.length > 0 && <ul className="max-w-prose list-disc space-y-1 pl-4 text-xs text-ps-label">{month.notes.map((s) => <li key={s}>{s}</li>)}</ul>}
      <Filing clientId={clientId} month={month} mayFile={mayFile} onDone={onDone} />
    </div>
  );
}

function WhatItComesTo({ month, anything }: { month: Gstr5Month; anything: boolean }) {
  const sum = (of: (r: Gstr5Month["table_11"][number]) => number) => month.table_11.reduce((t, r) => t + of(r), 0);
  const credit = sum((r) => r.igst_credit_paise + r.cess_credit_paise);
  const opening = month.opening_credit.igst_paise + month.opening_credit.cess_paise;
  const left = month.credit_left.igst_paise + month.credit_left.cess_paise;
  const { late } = month;
  const interest = (late?.interest ?? []).reduce((t, i) => t + i.paise, 0);
  return (
    <div className="max-w-prose space-y-1 text-xs text-ps-body">
      <p>
        {anything ? `${month.month} comes to ${formatPaise(sum((r) => r.payable_paise))} of tax. ${credit > 0 ? `Credit on imports pays ${formatPaise(credit)} and ` : ""}${formatPaise(sum((r) => r.cash_paise))} is paid in cash.`
          : `Nothing was sold or imported in ${month.month}. A return with nothing in it is still owed.`}
        {month.due_on ? ` It is due by ${formatDate(month.due_on)}.` : ""}
      </p>
      {opening > 0 && <p>{formatPaise(opening)} of credit was left by the return for {month.opening_credit.month_name}.</p>}
      {left > 0 && <p>{formatPaise(left)} of credit is left for the next month.</p>}
      {month.not_recorded_before.length > 0 && <p className="text-state-attention">Not recorded as filed: {month.not_recorded_before.join(", ")}. The portal takes a return only after the earlier ones, and any credit those months left is not counted here.</p>}
      {late && (
        <p className="text-state-attention">
          {late.days ? `${month.filed ? "Filed" : "If filed"} on ${formatDate(late.on)} it is ${late.days} ${late.days === 1 ? "day" : "days"} late: interest ${formatPaise(interest)}${late.fee_paise === null ? "" : `, late fee ${formatPaise(late.fee_paise)}`}. ` : ""}
          {late.said.join(" ")}
        </p>
      )}
    </div>
  );
}

function NotInTheForm({ month }: { month: Gstr5Month }) {
  if (month.no_table_for.length === 0) return null;
  return (
    <Callout tone="withheld">
      <p className="font-medium">In the books and in none of the tables.</p>
      <ul className="mt-1 list-disc space-y-1 pl-4">
        {month.no_table_for.map((n) => <li key={`${n.what}${n.number}`}>{n.what}{n.number ? ` ${n.number}` : ""}{n.dated ? `, ${formatDate(n.dated)}` : ""}, {formatPaise(n.taxable_paise)}. {n.why}</li>)}
      </ul>
    </Callout>
  );
}

function EarlierMonths({ title, rows }: { title: string; rows: readonly EarlierMonth[] }) {
  if (rows.length === 0) return null;
  return (
    <Callout tone="attention">
      <p className="font-medium">{title}</p>
      <ul className="mt-1 list-disc space-y-1 pl-4">{rows.map((r) => <li key={`${r.month}${r.number}`}>{r.number}, {r.month}. {r.why}</li>)}</ul>
    </Callout>
  );
}

function Filing({ clientId, month, mayFile, onDone }: { clientId: string; month: Gstr5Month; mayFile: boolean; onDone: (words: string) => Promise<void> }) {
  const [arn, setArn] = useState("");
  const [on, setOn] = useState("");
  const [refusal, setRefusal] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const here = { client_id: clientId, gstin: month.gstin, period: month.period };
  const today = todayIstISO();
  // A registration that ended inside the month files its last return without waiting for the month to end (section 39(5)).
  const ended = month.last_day < today || (month.registered_to !== null && month.registered_to < today);

  async function record() {
    setRefusal(null);
    if (!arn.trim()) { setRefusal("Enter the acknowledgement number (ARN) the portal gave."); return; }
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (!on) { setRefusal("Enter the day it was filed on the portal."); return; }
    try {
      const res = await gstr5Api.filed({ ...here, arn: arn.trim(), filed_on: on });
      if (!res.success || !res.data) { setRefusal(res.error ?? NOT_RECORDED); return; }
      await onDone([`The GSTR-5 of ${res.data.month} is recorded as filed.`, res.data.obligation && !res.data.obligation.closed ? res.data.obligation.message : null].filter(Boolean).join(" "));
    } catch (e) { setRefusal(failureSentence(e, NOT_RECORDED, "write")); }
  }

  async function takeBack() {
    if (!(await confirmDialog({ title: `Take off the filing of ${month.month}?`, message: "Only where it was recorded by mistake. The month opens to entries again, and what the return said is no longer kept. Its deadline on the calendar stays marked as filed.", confirmLabel: "Take it off" }))) return;
    setRefusal(null);
    try {
      const res = await gstr5Api.takeBack(here);
      if (!res.success) { setRefusal(res.error ?? NOT_CHANGED); return; }
      await onDone(`The GSTR-5 of ${month.month} is no longer recorded as filed.`);
    } catch (e) { setRefusal(failureSentence(e, NOT_CHANGED, "write")); }
  }

  const said = refusal && <Callout tone="problem">{refusal}</Callout>;
  if (month.filed) return mayFile ? <div className="space-y-2"><Button variant="link" size="sm" flight={flight} className="px-0" onClick={takeBack}>It was recorded by mistake</Button>{said}</div> : null;
  if (!ended) return <p className="text-xs text-ps-label">{month.month} has not ended, so its return cannot be filed yet.</p>;
  if (!mayFile) return <p className="text-xs text-ps-label">Recording the filing needs permission to approve GST returns.</p>;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <Field label="ARN" size="sm" className="w-52"><Input size="sm" value={arn} maxLength={40} onChange={(e) => setArn(e.target.value.toUpperCase())} /></Field>
        <Field label="Filed on" size="sm" className="w-44"><DateInput id={`gstr5-filed-on-${month.gstin}`} aria-label="Filed on" size="sm" value={on} onChange={setOn} notAfter={todayIstISO()} onStateChange={dates.watch("on", "Filed on", { afterMax: true })} /></Field>
        <Button size="sm" flight={flight} onClick={record}>Record as filed</Button>
      </div>
      {said}
    </div>
  );
}
