"use client";

/**
 * What a registration received from an Input Service Distributor, and the month whose GSTR-3B takes it, in Table 4(A)(4) (POST-B-102).
 *
 * A distributor kept here sends its documents here by itself. One whose books are elsewhere does not, so its invoice is typed.
 */
import { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { ClientGstRegistration } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { isdApi, type ReceivedDocument } from "@/lib/api/isd";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { oneOf } from "@/lib/forms/oneOf";
import { headsInWords, monthsToOpen } from "@/lib/gst/isdMonth";
import { gstPeriodLabel } from "@/lib/gst/period";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import type { Body } from "@/lib/api/contract";

const NOT_READ = "The credit received could not be read.";
const NOT_SAVED = "The document was not saved.";
const HEADS = [["igst", "Integrated tax"], ["cgst", "Central tax"], ["sgst", "State or UT tax"], ["cess", "Cess"]] as const;
const NO_CREDIT: Record<string, string> = {};

export function IsdReceived({ clientId, registrations }: { clientId: string; registrations: ClientGstRegistration[] }) {
  const mayWrite = usePermissions().can("gst", "compute");
  const [open, setOpen] = useState(false);
  const [gstin, setGstin] = useState(registrations[0]?.gstin ?? "");
  const [rows, setRows] = useState<ReceivedDocument[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    try {
      const res = await isdApi.received(clientId, gstin);
      const got = res.success ? objectWithLists<{ gstin: string; documents: ReceivedDocument[] }>(res.data, "documents") : null;
      if (!got) throw new Error(res.error ?? NOT_READ);
      setRows(got.documents);
    } catch (e) { setProblem(failureSentence(e, NOT_READ, "read")); }
  }, [clientId, gstin]);
  useEffect(() => { if (open && gstin) { setRows(null); setProblem(null); void load(); } }, [open, gstin, load]);

  async function takeBack(d: ReceivedDocument) {
    if (!(await confirmDialog({ title: `Take off ${d.document_no}?`, message: "Only for one typed by mistake. Its credit leaves that month's GSTR-3B.", confirmLabel: "Take it off" }))) return;
    setProblem(null); setSaid(null);
    try {
      const res = await isdApi.takeBackReceived(clientId, d.id);
      if (!res.success) { setProblem(res.error ?? "It was not taken off."); return; }
      setSaid(`${d.document_no} is taken off.`);
      await load();
    } catch (e) { setProblem(failureSentence(e, "It was not taken off.", "write")); }
  }

  return (
    <section aria-label="Credit from a distributor" className="rounded-lg border border-ps-border bg-white p-4">
      <Button variant="link" size="sm" className="px-0" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />} Credit from an Input Service Distributor</Button>
      {open && (
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <Field label="Received by" size="sm" className="w-64"><Select size="sm" value={gstin} onChange={(e) => { setGstin(e.target.value); setSaid(null); setAdding(false); }}>
              {registrations.map((r) => <option key={r.gstin} value={r.gstin}>{r.gstin}{r.trade_name ? `, ${r.trade_name}` : ""}</option>)}
            </Select></Field>
            {mayWrite && !adding && <Button size="sm" variant="outline" onClick={() => { setAdding(true); setSaid(null); }}><Plus size={13} /> Record a document</Button>}
          </div>
          {said && <Callout tone="note">{said}</Callout>}
          {problem && <Callout tone="problem">{problem}</Callout>}
          {adding && <ReceivedForm clientId={clientId} gstin={gstin} onCancel={() => setAdding(false)} onSaved={async (words) => { setAdding(false); setProblem(null); setSaid(words); await load(); }} />}
          {rows === null ? (!problem && <LoadingRegion label="Reading the credit received"><SkeletonText lines={3} /></LoadingRegion>) : rows.length === 0 ? (
            <p className="text-xs text-ps-label">Nothing has come to {gstin} from a distributor. What a distributor kept here sends appears by itself. One kept elsewhere sends an invoice, which is recorded here.</p>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-ps-border">
              <table className="w-full text-xs">
                <thead><tr className="bg-ps-bg text-left text-ps-label">
                  <th scope="col" className="px-3 py-2 font-semibold">Document</th><th scope="col" className="px-3 py-2 font-semibold">From</th><th scope="col" className="px-3 py-2 font-semibold">Credit</th>
                  <th scope="col" className="px-3 py-2 font-semibold">In the GSTR-3B of</th><th scope="col" className="px-3 py-2 text-right font-semibold"><span className="sr-only">Take it off</span></th>
                </tr></thead>
                <tbody className="divide-y divide-ps-border">
                  {rows.map((d) => (
                    <tr key={d.id} className="align-top">
                      <td className="px-3 py-2 text-ps-ink">{d.document_no}<span className="block text-2xs text-ps-label">{d.kind === "invoice" ? "Invoice" : "Credit note"}, {formatDate(d.document_date)}</span></td>
                      <td className="px-3 py-2 font-mono text-ps-body">{d.isd_gstin}</td>
                      <td className="px-3 py-2 text-ps-body">{d.kind === "credit_note" && d.eligible_paise > 0 ? "Less " : ""}{headsInWords(d.eligible) || "None to take"}{d.ineligible_paise !== 0 && <span className="block text-2xs text-ps-label">{formatPaise(d.ineligible_paise)} not eligible</span>}</td>
                      <td className="px-3 py-2 text-ps-body">{d.taken_in ?? <span className="text-state-attention">Waits for the distributor&apos;s GSTR-6</span>}</td>
                      <td className="px-3 py-2 text-right">{mayWrite && d.typed && <Button variant="plain" size="none" flight={flight} aria-label={`Take off ${d.document_no}`} className="text-2xs text-link hover:underline" onClick={() => takeBack(d)}>Take off</Button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

type ReceivedKind = Body<"POST /api/isd/received">["kind"];
const RECEIVED_KINDS: readonly ReceivedKind[] = ["invoice", "credit_note"];

function ReceivedForm({ clientId, gstin, onCancel, onSaved }: { clientId: string; gstin: string; onCancel: () => void; onSaved: (words: string) => Promise<void> }) {
  const months = monthsToOpen(todayIstISO());
  const [form, setForm] = useState({ isd: "", kind: "invoice" as ReceivedKind, number: "", period: months[1] ?? months[0] });
  const [day, setDay] = useState("");
  const [eligible, setEligible] = useState(NO_CREDIT);
  const [ineligible, setIneligible] = useState(NO_CREDIT);
  const [someNot, setSomeNot] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const set = (field: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [field]: e.target.value });

  async function save() {
    setRefusal(null);
    if (!form.isd.trim() || !form.number.trim()) { setRefusal("Enter the distributor's GSTIN and the document's number."); return; }
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (!day) { setRefusal("Enter the date on the document."); return; }
    const typed: TypedBox[] = [...HEADS.map(([k, name]): TypedBox => [name, eligible[k] ?? ""]), ...HEADS.map(([k, name]): TypedBox => [`${name}, not eligible`, someNot ? ineligible[k] ?? "" : ""])];
    const unread = unreadableBoxesSentence(typed);
    if (unread) { setRefusal(unread); return; }
    const heldIn = (boxes: Record<string, string>) => Object.fromEntries(HEADS.filter(([k]) => (boxes[k] ?? "").trim()).map(([k]) => [k, paiseFromRupeeInput(boxes[k]) ?? 0]));
    try {
      const res = await isdApi.recordReceived({ client_id: clientId, gstin, isd_gstin: form.isd.trim().toUpperCase(), kind: form.kind, document_no: form.number.trim(), document_date: day, period: form.period,
        eligible: heldIn(eligible), ineligible: someNot ? heldIn(ineligible) : {} });
      if (!res.success || !res.data) { setRefusal(res.error ?? NOT_SAVED); return; }
      await onSaved(`${res.data.document_no} is recorded. Its credit is in the GSTR-3B of ${gstPeriodLabel(form.period)}.`);
    } catch (e) { setRefusal(failureSentence(e, NOT_SAVED, "write")); }
  }

  const boxes = (held: Record<string, string>, put: (next: Record<string, string>) => void, after: string) => (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
      {HEADS.map(([k, name]) => <Field key={k} label={`${name}${after} (₹)`} size="sm"><Input size="sm" inputMode="decimal" className="text-right" value={held[k] ?? ""} onChange={(e) => put({ ...held, [k]: e.target.value })} /></Field>)}
    </div>
  );
  return (
    <div className="space-y-3 rounded-lg border border-ps-border bg-ps-bg p-3" role="group" aria-label="A document from a distributor kept elsewhere">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Field label="Distributor's GSTIN" size="sm"><Input size="sm" className="font-mono" maxLength={15} value={form.isd} onChange={(e) => setForm({ ...form, isd: e.target.value.toUpperCase() })} /></Field>
        <Field label="What it is" size="sm"><Select size="sm" value={form.kind} onChange={(e) => setForm({ ...form, kind: oneOf(RECEIVED_KINDS, e.target.value) ?? form.kind })}><option value="invoice">Invoice</option><option value="credit_note">Credit note</option></Select></Field>
        <Field label="Its number" size="sm"><Input size="sm" maxLength={16} value={form.number} onChange={set("number")} /></Field>
        <Field label="Date on it" size="sm"><DateInput id={`isd-received-dated-${gstin}`} aria-label="Date on it" value={day} onChange={setDay} notAfter={todayIstISO()} onStateChange={dates.watch("day", "Date on it", { afterMax: true })} size="sm" /></Field>
        <Field label="Shown in the GSTR-2B of" size="sm"><Select size="sm" value={form.period} onChange={set("period")}>{months.map((p) => <option key={p} value={p}>{gstPeriodLabel(p)}</option>)}</Select></Field>
      </div>
      {boxes(eligible, setEligible, "")}
      {someNot ? boxes(ineligible, setIneligible, ", not eligible") : <Button variant="link" size="sm" className="px-0" onClick={() => setSomeNot(true)}>Some of it is marked not eligible</Button>}
      {refusal && <p role="alert" className="text-xs text-state-problem">{refusal}</p>}
      <div className="flex gap-2">
        <Button size="sm" flight={flight} onClick={save}>Save</Button>
        <Button size="sm" variant="outline" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}
