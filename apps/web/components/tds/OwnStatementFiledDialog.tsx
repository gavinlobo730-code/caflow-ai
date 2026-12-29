"use client";

/** The client filed and paid on the income-tax portal: what the portal gave (POST-A-592). */
import { useState } from "react";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input } from "@/components/ui/field";
import { DateInput } from "@/components/ui/date-input";
import { failureSentence } from "@/lib/api/failureSentence";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import type { OwnStatement } from "@/lib/tds/ownStatements";
import { recordOwnStatementFiled } from "@/lib/tds/ownStatementRequests";

const DATE_BOX = "w-full rounded-lg border border-ps-border bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand";

export function OwnStatementFiledDialog({ clientId, statement, onClose, onSaved }: { clientId: string; statement: OwnStatement; onClose: () => void; onSaved: (calendar: string | null) => void }) {
  const [f, setF] = useState({ acknowledgement: "", filed_on: "", paid_on: "", bsr: "", serial: "" });
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dates = useDateProblems();

  async function save() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    if (!f.acknowledgement.trim() || !f.filed_on || !f.paid_on) { setErr("Type the acknowledgement number, the day it was filed and the day the tax was paid."); return; }
    if (f.bsr.trim() && !/^\d{7}$/.test(f.bsr.trim())) { setErr("BSR code: it is seven digits."); return; }
    setSaving(true); setErr(null);
    try {
      const got = await recordOwnStatementFiled(clientId, statement.id, { acknowledgement_no: f.acknowledgement.trim(), filed_on: f.filed_on, paid_on: f.paid_on, bsr_code: f.bsr.trim() || null, challan_serial: f.serial.trim() || null });
      onSaved(got.calendar?.message ?? null);
    } catch (e) { setErr(failureSentence(e, "It was not recorded.")); }
    finally { setSaving(false); }
  }

  return (
    <Modal title={`${statement.prepared.form} filed by the client`} maxWidthClass="max-w-[560px]" onClose={() => { if (!saving) onClose(); }}
      note="The figures are then kept as they were filed. Record this only after the portal has given the acknowledgement."
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" disabled={saving} onClick={onClose}>Cancel</Button>
          <Button size="sm" disabled={saving} onClick={save}>{saving ? "Recording…" : "Record as filed"}</Button>
        </div>
      }>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Acknowledgement number" required className="sm:col-span-2"><Input value={f.acknowledgement} onChange={(e) => setF((was) => ({ ...was, acknowledgement: e.target.value }))} /></Field>
        <div>
          <label htmlFor="own-filed-on" className="mb-1 block text-xs font-medium text-ps-label">Filed on</label>
          <DateInput id="own-filed-on" value={f.filed_on} notAfter={todayIstISO()} onChange={(v) => setF((was) => ({ ...was, filed_on: v }))}
            onStateChange={dates.watch("own-filed-on", "Filed on", { afterMax: true })} className={DATE_BOX} />
        </div>
        <div>
          <label htmlFor="own-paid-on" className="mb-1 block text-xs font-medium text-ps-label">Tax paid on</label>
          <DateInput id="own-paid-on" value={f.paid_on} notAfter={todayIstISO()} onChange={(v) => setF((was) => ({ ...was, paid_on: v }))}
            onStateChange={dates.watch("own-paid-on", "Tax paid on", { afterMax: true })} className={DATE_BOX} />
        </div>
        <Field label="BSR code"><Input inputMode="numeric" value={f.bsr} onChange={(e) => setF((was) => ({ ...was, bsr: e.target.value }))} /></Field>
        <Field label="Challan serial number"><Input value={f.serial} onChange={(e) => setF((was) => ({ ...was, serial: e.target.value }))} /></Field>
      </div>
      {err && <Callout tone="problem" className="mt-3">{err}</Callout>}
    </Modal>
  );
}
