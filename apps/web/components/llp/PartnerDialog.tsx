"use client";

/** One partner of an LLP, as fields 7 and 8 of Form 11 ask for them (POST-A-614). A box left blank stays unknown, and the return names it. */
import { useState } from "react";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input, Select } from "@/components/ui/field";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { paiseFromRupeeInput, unreadableBoxesSentence } from "@/lib/money/rupeeInput";
import { BODY_KINDS, boxOf, LLP, NUMBER_KINDS, saidFrom, saidText, saveLlp, type LlpPartner } from "@/lib/llp/llpAnnual";
import type { Body } from "@/lib/api/contract";

function starting(p: LlpPartner | null) {
  return {
    kind: (p?.kind ?? "individual") as LlpPartner["kind"], body_type: (p?.body_type ?? "") as NonNullable<LlpPartner["body_type"]> | "", name: p?.name ?? "", designated: saidText(p ? p.designated : null), identifier_kind: (p?.identifier_kind ?? "") as NonNullable<LlpPartner["identifier_kind"]> | "",
    identifier: p?.identifier ?? "", address: p?.address ?? "", country: p?.country ?? "", nominee_name: p?.nominee_name ?? "", nominee_identifier: p?.nominee_identifier ?? "",
    nominee_designation: p?.nominee_designation ?? "", appointed_on: p?.appointed_on ?? "", ceased_on: p?.ceased_on ?? "", designation_changed_on: p?.designation_changed_on ?? "",
    previous_designation: p?.previous_designation ?? "", previous_name: p?.previous_name ?? "", obligation: boxOf(p?.obligation_paise), received: boxOf(p?.received_paise),
    resident: saidText(p?.resident_in_india), llps: p?.llps_count?.toString() ?? "", companies: p?.companies_count?.toString() ?? "", notes: p?.notes ?? "",
  };
}

export function PartnerDialog({ clientId, partner, onClose, onSaved }: { clientId: string; partner: LlpPartner | null; onClose: () => void; onSaved: (name: string) => void }) {
  const [f, setF] = useState(() => starting(partner));
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dates = useDateProblems();
  const put = (key: keyof typeof f) => (e: { target: { value: string } }) => setF((was) => ({ ...was, [key]: e.target.value }));
  const day = (key: keyof typeof f) => (value: string) => setF((was) => ({ ...was, [key]: value }));
  const person = f.kind === "individual";
  const text = (label: string, key: keyof typeof f, hint?: string) => <Field label={label} hint={hint}><Input value={f[key]} onChange={put(key)} /></Field>;
  const yesNo = (label: string, key: keyof typeof f, hint?: string) => (
    <Field label={label} hint={hint}>
      <Select value={f[key]} onChange={put(key)}><option value="">Not known yet</option><option value="yes">Yes</option><option value="no">No</option></Select>
    </Field>
  );

  async function save() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    if (!f.name.trim()) { setErr("Name: type the partner's name."); return; }
    if (!f.designated) { setErr("Designated partner: say Yes or No."); return; }
    const unreadable = unreadableBoxesSentence([["Contribution agreed", f.obligation], ["Contribution received", f.received]]);
    if (unreadable) { setErr(unreadable); return; }
    if ([f.llps, f.companies].some((n) => n.trim() && !/^\d{1,4}$/.test(n.trim()))) { setErr("The number of LLPs and companies has to be a whole number."); return; }
    const count = (n: string) => (n.trim() ? Number.parseInt(n.trim(), 10) : null);
    const typedSum = (typed: string) => (typed.trim() ? paiseFromRupeeInput(typed) : null);
    setSaving(true); setErr(null);
    try {
      const said = {
        kind: f.kind, body_type: person ? null : f.body_type || null, name: f.name, designated: saidFrom(f.designated) === true, identifier_kind: f.identifier_kind || null, identifier: f.identifier || null,
        address: f.address, country: f.country, nominee_name: person ? null : f.nominee_name, nominee_identifier: person ? null : f.nominee_identifier,
        nominee_designation: person ? null : f.nominee_designation, appointed_on: f.appointed_on || null, ceased_on: f.ceased_on || null, designation_changed_on: f.designation_changed_on || null,
        previous_designation: f.previous_designation, previous_name: f.previous_name, obligation_paise: typedSum(f.obligation), received_paise: typedSum(f.received),
        resident_in_india: saidFrom(f.resident), llps_count: count(f.llps), companies_count: count(f.companies), notes: f.notes,
      };
      if (partner) await saveLlp(LLP.partner(clientId, partner.id), "PUT", said satisfies Body<"PUT /api/llp/{client_id}/partners/{partner_id}">);
      else await saveLlp(LLP.partners(clientId), "POST", said satisfies Body<"POST /api/llp/{client_id}/partners">);
      onSaved(f.name.trim());
    } catch (e) { setErr(e instanceof Error ? e.message : "That did not save."); }
    finally { setSaving(false); }
  }

  return (
    <Modal title={partner ? `Change ${partner.name}` : "Add a partner"} maxWidthClass="max-w-[760px]" onClose={() => { if (!saving) onClose(); }}
      note="What you do not know yet can stay blank. Form 11 will say what is missing."
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" disabled={saving} onClick={onClose}>Cancel</Button>
          <Button size="sm" disabled={saving} onClick={save}>{saving ? "Saving…" : "Save"}</Button>
        </div>
      }>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Kind of partner">
          <Select value={f.kind} onChange={(e) => setF((was) => ({ ...was, kind: e.target.value as LlpPartner["kind"], identifier_kind: "" }))}>
            <option value="individual">A person</option><option value="body_corporate">A company or another LLP</option>
          </Select>
        </Field>
        {!person && (
          <Field label="What it is">
            <Select value={f.body_type} onChange={put("body_type")}><option value="">Choose</option>{BODY_KINDS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</Select>
          </Field>
        )}
        <Field label="Name" required><Input value={f.name} onChange={put("name")} /></Field>
        {yesNo("Designated partner", "designated")}
        <Field label="Kind of number">
          <Select value={f.identifier_kind} onChange={put("identifier_kind")}><option value="">None yet</option>{NUMBER_KINDS[f.kind].map(([key, label]) => <option key={key} value={key}>{label}</option>)}</Select>
        </Field>
        {text("Number", "identifier")}
        {yesNo("Resident in India", "resident", "In India for 120 days or more in the financial year (section 7 of the LLP Act).")}
        {text("Country", "country")}
        <div className="sm:col-span-2">{text("Address", "address")}</div>
        <Field label="Contribution agreed (₹)"><Input inputMode="decimal" value={f.obligation} onChange={put("obligation")} /></Field>
        <Field label="Contribution received (₹)"><Input inputMode="decimal" value={f.received} onChange={put("received")} /></Field>
        <div>
          <label htmlFor="llp-partner-appointed" className="mb-1 block text-xs font-medium text-ps-label">Became a partner on</label>
          <DateInput id="llp-partner-appointed" value={f.appointed_on} onChange={day("appointed_on")} onStateChange={dates.watch("appointed", "Became a partner on")} />
        </div>
        <div>
          <label htmlFor="llp-partner-ceased" className="mb-1 block text-xs font-medium text-ps-label">Left on</label>
          <DateInput id="llp-partner-ceased" value={f.ceased_on} onChange={day("ceased_on")} onStateChange={dates.watch("ceased", "Left on")} />
        </div>
        {!person && text("Nominee's name", "nominee_name")}
        {!person && text("Nominee's DPIN or PAN", "nominee_identifier")}
        {!person && text("Nominee's designation", "nominee_designation")}
        {text("Other LLPs where a partner", "llps", "How many.")}
        {text("Companies where a director", "companies", "How many.")}
      </div>
      <details className="mt-3 rounded-lg border border-ps-border p-3" open={Boolean(partner?.designation_changed_on || partner?.previous_name || partner?.notes)}>
        <summary className="cursor-pointer text-xs font-medium text-ps-label">A change of designation or name, and notes</summary>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="llp-partner-changed" className="mb-1 block text-xs font-medium text-ps-label">Designation changed on</label>
            <DateInput id="llp-partner-changed" value={f.designation_changed_on} onChange={day("designation_changed_on")} onStateChange={dates.watch("changed", "Designation changed on")} />
          </div>
          {text("Designation before", "previous_designation")}
          {text("Name before", "previous_name")}
          {text("Notes", "notes")}
        </div>
      </details>
      {err && <Callout tone="problem" className="mt-3">{err}</Callout>}
    </Modal>
  );
}
