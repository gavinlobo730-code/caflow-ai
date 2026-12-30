"use client";

/**
 * GST a customer deducted from what it pays this client, or a marketplace collected on the client's sales (CGST Act sections 51(5) and 52(7), POST-B-102).
 *
 * It is money in the client's electronic cash ledger once it is accepted on the portal, and no input tax credit. The figures are the certificate's; the invoice it settles owes less by it.
 */
import { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { useJournalParties } from "@/components/journal/LineParty";
import { CustomerLookup } from "@/components/lookups/CustomerLookup";
import { api, type ClientGstRegistration } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { gstTdsApi, type TaxTaken, type TaxTakenList } from "@/lib/api/gstTds";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { oneOf } from "@/lib/forms/oneOf";
import { headsInWords } from "@/lib/gst/isdMonth";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { useList } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";

const NOT_READ = "The tax customers deducted could not be read.";
const NOT_SAVED = "It was not saved.";
const HEADS = [["igst_paise", "Integrated tax"], ["cgst_paise", "Central tax"], ["sgst_paise", "State or UT tax"]] as const;
type TakenKind = Body<"POST /api/gst-tds/credits">["kind"];
const WHAT: Record<TakenKind, string> = { tds: "Deducted by a customer", tcs: "Collected by a marketplace" };
const TAKEN_KINDS: readonly TakenKind[] = ["tds", "tcs"];
interface OpenInvoice { id: string; number: string | null; date: string; outstanding_paise: number }

export function TaxCustomersDeducted({ clientId, registrations, open: asked }: { clientId: string; registrations: ClientGstRegistration[]; open: boolean }) {
  const mayWrite = usePermissions().can("gst", "compute");
  const [open, setOpen] = useState(asked);
  const [held, setHeld] = useState<TaxTakenList | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [accepting, setAccepting] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const list = useList(held?.rows ?? [], { on: (r) => r.taken_on, customer: (r) => `${r.customer} ${r.invoice_no ?? ""} ${r.voucher_no}`, tax: (r) => r.tax_paise, accepted: (r) => r.accepted_on ?? "" });
  useEffect(() => { if (asked) setOpen(true); }, [asked]);

  const load = useCallback(async () => {
    try {
      const res = await gstTdsApi.taken(clientId);
      const got = res.success ? objectWithLists<TaxTakenList>(res.data, "rows") : null;
      if (!got) throw new Error(res.error ?? NOT_READ);
      setHeld(got);
    } catch (e) { setProblem(failureSentence(e, NOT_READ, "read")); }
  }, [clientId]);
  useEffect(() => { if (open) { setHeld(null); setProblem(null); void load(); } }, [open, load]);

  async function takeBack(r: TaxTaken) {
    if (!(await confirmDialog({ title: `Take back ${r.voucher_no}?`, confirmLabel: "Take it back", message: `Only for one recorded by mistake. Its ledger entry is reversed and ${r.customer} owes ${formatPaise(r.tax_paise)} again.` }))) return;
    setProblem(null); setSaid(null);
    try {
      const res = await gstTdsApi.takeBackTaken(clientId, r.id);
      if (!res.success) { setProblem(res.error ?? "It was not taken back."); return; }
      setSaid(`${r.voucher_no} is taken back.`);
      await load();
    } catch (e) { setProblem(failureSentence(e, "It was not taken back.", "write")); }
  }

  return (
    <section aria-label="Tax customers deducted" className="rounded-lg border border-ps-border bg-white p-4">
      <Button variant="link" size="sm" className="px-0" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />} GST customers deducted from this client</Button>
      {open && (
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <p className="max-w-prose text-xs text-ps-label">
              A Government customer, a buyer of metal scrap or a marketplace takes GST out of what it pays. It reaches the client&apos;s cash ledger once the client accepts it under TDS and TCS Credit Received
              on the GST portal and files that form. It is not input tax credit.
              When it pays tax, a journal debits the GST ledger it paid and credits GST Deducted by Customers.
            </p>
            {mayWrite && !adding && <Button size="sm" variant="outline" onClick={() => { setAdding(true); setSaid(null); }}><Plus size={13} /> Record one</Button>}
          </div>
          {said && <Callout tone="note">{said}</Callout>}
          {problem && <Callout tone="problem">{problem}</Callout>}
          {adding && <TakenForm clientId={clientId} registrations={registrations} onCancel={() => setAdding(false)} onSaved={async (words) => { setAdding(false); setProblem(null); setSaid(words); await load(); }} />}
          {held === null ? (!problem && <LoadingRegion label="Reading the tax deducted"><SkeletonText lines={3} /></LoadingRegion>) : held.rows.length === 0 ? <p className="text-xs text-ps-label">None is recorded.</p> : (
            <>
              <p className="text-xs text-ps-body">Accepted on the portal: {formatPaise(held.accepted_paise)}. Not accepted yet: {formatPaise(held.waiting_paise)}.</p>
              <div className="overflow-x-auto rounded-lg border border-ps-border">
                <ListSearch list={list} label="Search the tax customers deducted" of={clientId} />
                <table className="w-full text-xs">
                  <thead><tr className="bg-ps-bg text-left text-ps-label">
                    <SortTh list={list} by="on" className="px-3 py-2 text-left font-semibold">Taken on</SortTh><SortTh list={list} by="customer" className="px-3 py-2 text-left font-semibold">Customer</SortTh>
                    <SortTh list={list} by="tax" className="px-3 py-2 text-left font-semibold">Tax</SortTh><SortTh list={list} by="accepted" className="px-3 py-2 text-left font-semibold">Accepted</SortTh>
                    <th scope="col" className="px-3 py-2 text-right font-semibold"><span className="sr-only">Take it back</span></th>
                  </tr></thead>
                  <tbody className="divide-y divide-ps-border">
                    {list.rows.map((r) => (
                      <tr key={r.id} className="align-top">
                        <td className="whitespace-nowrap px-3 py-2 text-ps-body">{formatDate(r.taken_on)}<span className="block font-mono text-2xs text-ps-label">{r.voucher_no}</span></td>
                        <td className="px-3 py-2 text-ps-ink">{r.customer}<span className="block text-2xs text-ps-label">{WHAT[r.kind]}{r.invoice_no ? `, on ${r.invoice_no}` : ""}</span></td>
                        <td className="px-3 py-2 text-ps-body">{headsInWords(r)}<span className="block text-2xs text-ps-label">from {formatPaise(r.liable_paise)}</span></td>
                        <td className="px-3 py-2 text-ps-body">
                          {accepting === r.id ? <Accept clientId={clientId} row={r} onClose={() => setAccepting(null)} onSaved={async (words) => { setAccepting(null); setProblem(null); setSaid(words); await load(); }} /> : <>
                            {r.accepted_on ? formatDate(r.accepted_on) : <span className="text-state-attention">Not yet</span>}
                            {mayWrite && <Button variant="plain" size="none" className="ml-2 text-2xs text-link hover:underline" aria-label={`${r.accepted_on ? "Change the day" : "Record the day"} ${r.voucher_no} was accepted`} onClick={() => setAccepting(r.id)}>{r.accepted_on ? "Change" : "Record the day"}</Button>}
                          </>}
                        </td>
                        <td className="px-3 py-2 text-right">{mayWrite && <Button variant="plain" size="none" flight={flight} className="text-2xs text-link hover:underline" aria-label={`Take back ${r.voucher_no}`} onClick={() => takeBack(r)}>Take back</Button>}</td>
                      </tr>
                    ))}
                    <NoMatchRow list={list} span={5} />
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}
    </section>
  );
}

function Accept({ clientId, row, onClose, onSaved }: { clientId: string; row: TaxTaken; onClose: () => void; onSaved: (words: string) => Promise<void> }) {
  const [on, setOn] = useState(row.accepted_on ?? "");
  const [refusal, setRefusal] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();

  async function save() {
    setRefusal(null);
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (!on && !row.accepted_on) { setRefusal("Enter the day it was accepted on the portal."); return; }
    try {
      const res = await gstTdsApi.accepted(clientId, row.id, on || null);
      if (!res.success) { setRefusal(res.error ?? NOT_SAVED); return; }
      await onSaved(on ? `${row.voucher_no} was accepted on ${formatDate(on)}.` : `${row.voucher_no} is no longer recorded as accepted.`);
    } catch (e) { setRefusal(failureSentence(e, NOT_SAVED, "write")); }
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <DateInput id={`gst-taken-accepted-${row.id}`} aria-label={`Day ${row.voucher_no} was accepted`} size="sm" className="w-36" value={on} onChange={setOn} notAfter={todayIstISO()} onStateChange={dates.watch("on", "Accepted on", { afterMax: true })} />
      <Button size="sm" flight={flight} onClick={save}>Save</Button><Button size="sm" variant="outline" onClick={onClose}>Cancel</Button>
      {refusal && <p role="alert" className="w-full text-state-problem">{refusal}</p>}
    </div>
  );
}

function TakenForm({ clientId, registrations, onCancel, onSaved }: { clientId: string; registrations: ClientGstRegistration[]; onCancel: () => void; onSaved: (words: string) => Promise<void> }) {
  const { parties, recent, problem } = useJournalParties(clientId, "customer", true);
  const [form, setForm] = useState({ gstin: registrations[0]?.gstin ?? "", kind: "tds" as TakenKind, customer: "", invoice: "", theirs: "", liable: "", igst_paise: "", cgst_paise: "", sgst_paise: "" });
  const [taken, setTaken] = useState("");
  const [accepted, setAccepted] = useState("");
  const [invoices, setInvoices] = useState<OpenInvoice[]>([]);
  const [notListed, setNotListed] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const set = (field: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [field]: e.target.value });
  const customer = form.customer;

  useEffect(() => {
    setInvoices([]); setNotListed(null);
    if (!customer) return;
    let current = true;
    api.accounting.journalPartyDocuments(clientId, "customer", customer)
      .then((res) => { if (current) { setInvoices(arrayOrEmpty<OpenInvoice>(res.data?.documents)); if (!res.success) setNotListed(res.error ?? "The open invoices could not be read."); } })
      .catch((e) => { if (current) setNotListed(failureSentence(e, "The open invoices could not be read.")); });
    return () => { current = false; };
  }, [clientId, customer]);

  async function save() {
    setRefusal(null);
    if (!form.customer) { setRefusal("Choose the customer."); return; }
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (!taken) { setRefusal("Enter the day the tax was taken."); return; }
    const typed: TypedBox[] = [["Amount it was taken from", form.liable, "amount"], ...HEADS.map(([k, name]): TypedBox => [name, form[k], "amount"])];
    const unread = unreadableBoxesSentence(typed);
    if (unread) { setRefusal(unread); return; }
    const liable = paiseFromRupeeInput(form.liable);
    if (!liable) { setRefusal("Enter the amount the tax was taken from, without tax."); return; }
    const tax = Object.fromEntries(HEADS.filter(([k]) => form[k].trim()).map(([k]) => [k, paiseFromRupeeInput(form[k]) ?? 0]));
    try {
      const res = await gstTdsApi.recordTaken({ client_id: clientId, gstin: form.gstin, kind: form.kind, customer_id: form.customer, sales_invoice_id: form.invoice || null, taken_by_gstin: form.theirs.trim() || null,
        taken_on: taken, liable_paise: liable, ...tax, accepted_on: accepted || null });
      if (!res.success || !res.data) { setRefusal(res.error ?? NOT_SAVED); return; }
      await onSaved(`${res.data.voucher_no} is recorded. ${res.data.customer} owes that much less.`);
    } catch (e) { setRefusal(failureSentence(e, NOT_SAVED, "write")); }
  }

  return (
    <div role="group" aria-label="Tax a customer deducted" className="space-y-3 rounded-lg border border-ps-border bg-ps-bg p-3 text-xs">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Field label="What it is" size="sm"><Select size="sm" value={form.kind} onChange={(e) => setForm({ ...form, kind: oneOf(TAKEN_KINDS, e.target.value) ?? form.kind })}><option value="tds">{WHAT.tds}</option><option value="tcs">{WHAT.tcs}</option></Select></Field>
        <Field label="Our registration" size="sm"><Select size="sm" value={form.gstin} onChange={set("gstin")}>{registrations.map((r) => <option key={r.gstin} value={r.gstin}>{r.gstin}{r.trade_name ? `, ${r.trade_name}` : ""}</option>)}</Select></Field>
        <Field label="Customer" size="sm"><CustomerLookup customers={parties} recent={recent} value={customer} onChange={(v) => setForm({ ...form, customer: v, invoice: "" })} size="sm" ariaLabel="Customer" /></Field>
        <Field label="Invoice" size="sm"><Select size="sm" value={form.invoice} disabled={!customer} onChange={set("invoice")}>
          <option value="">On account, no invoice</option>{invoices.map((d) => <option key={d.id} value={d.id}>{`${d.number ?? "No number"}, ${formatDate(d.date)}, ${formatPaise(d.outstanding_paise)} open`}</option>)}
        </Select></Field>
        <Field label="Their GSTIN on the certificate" size="sm"><Input size="sm" className="font-mono" maxLength={15} value={form.theirs} onChange={(e) => setForm({ ...form, theirs: e.target.value.toUpperCase() })} /></Field>
        <Field label="Taken on" size="sm"><DateInput id="gst-taken-on" aria-label="Taken on" size="sm" value={taken} onChange={setTaken} notAfter={todayIstISO()} onStateChange={dates.watch("taken", "Taken on", { afterMax: true })} /></Field>
        <Field label="Amount it was taken from, without tax (₹)" size="sm"><Input size="sm" inputMode="decimal" className="text-right" value={form.liable} onChange={set("liable")} /></Field>
        {HEADS.map(([k, name]) => <Field key={k} label={`${name} (₹)`} size="sm"><Input size="sm" inputMode="decimal" className="text-right" value={form[k]} onChange={set(k)} /></Field>)}
        <Field label="Accepted on the portal on" size="sm"><DateInput id="gst-taken-accepted-new" aria-label="Accepted on the portal on" size="sm" value={accepted} onChange={setAccepted} notAfter={todayIstISO()} onStateChange={dates.watch("accepted", "Accepted on the portal on", { afterMax: true })} /></Field>
      </div>
      {(problem || notListed) && <p className="text-state-problem">{problem || notListed}</p>}
      {refusal && <Callout tone="problem">{refusal}</Callout>}
      <div className="flex gap-2"><Button size="sm" flight={flight} onClick={save}>Save</Button><Button size="sm" variant="outline" onClick={onCancel}>Cancel</Button></div>
    </div>
  );
}
