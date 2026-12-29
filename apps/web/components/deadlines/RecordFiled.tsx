"use client";

/**
 * RecordFiled — say that one return was filed on the government's own site, when, and under which number (POST-B-328).
 *
 * The day is typed and never offered: a filing is often recorded days after the portal, and the day locks the period (`components/compliance/MarkFiledModal`). What a reference
 * number may look like is the server's to judge. This files nothing. CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
 */
import { useRef, useState } from "react";
import { recordOne, type DeskKind, type DeskRow, type KeptFiling } from "@/lib/api/returnsDesk";
import { REFERENCE_WORDS } from "@/components/deadlines/words";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";

export function RecordFiled({ kind, row, onRecorded, onClose }: {
  kind: DeskKind;
  row: DeskRow;
  /** `note` is what the compliance calendar was left saying, where the CA should know it. */
  onRecorded: (note: string | null) => void;
  onClose: () => void;
}) {
  const words = REFERENCE_WORDS[kind];
  const choices = row.form_choices ?? [];
  const [reference, setReference] = useState("");
  const [day, setDay] = useState("");
  const [form, setForm] = useState(choices.length === 1 ? choices[0] : "");
  const { flight, pending } = useSingleFlight();
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();
  const kept = useRef<KeptFiling>({ id: null });

  async function record() {
    if (dates.first) { dates.refuseWith(setError); return; }
    setError(null);
    try {
      onRecorded(await recordOne(kind, row, { reference: reference.trim(), on: day, form: form || undefined }, kept.current));
    } catch (e) {
      setError(failureSentence(e, "The filing was not recorded.", "write"));
    }
  }

  return (
    <Modal title={`${row.form_label} filed`} maxWidthClass="max-w-md" onClose={() => { if (!pending) onClose(); }}
      note={[row.client_name, row.gstin ?? row.company_name, row.period_label].filter(Boolean).join(" · ")}>
      <div className="space-y-3">
        {choices.length > 1 && (
          <Field label="Filed on form">
            <Select value={form} onChange={(e) => setForm(e.target.value)}>
              <option value="">Choose the form</option>
              {choices.map((f) => <option key={f} value={f}>{f}</option>)}
            </Select>
          </Field>
        )}
        <Field label={words.label} hint={words.hint}>
          <Input value={reference} onChange={(e) => setReference(e.target.value)} autoComplete="off" maxLength={60} />
        </Field>
        <div>
          <label htmlFor="desk-filed-on" className="mb-1 block text-xs font-medium text-ps-label">Filed on</label>
          <DateInput className="py-1.5 w-auto" id="desk-filed-on" value={day} onChange={setDay} notAfter={todayIstISO()} onStateChange={dates.watch("filed", "Filed on", { afterMax: true })} />
          <p className="mt-1 text-2xs text-ps-hint">The day it was filed on {words.site}.{words.closes ? ` ${words.closes}` : ""}</p>
        </div>
        {error && <Callout tone="problem">{error}</Callout>}
        <div className="flex justify-end gap-2 pt-1">
          <Button type="button" variant="outline" size="sm" disabled={pending} onClick={onClose}>Cancel</Button>
          <Button type="button" size="sm" flight={flight} disabled={day === "" || (choices.length > 1 && form === "") || (words.needed && reference.trim() === "")} onClick={record}>
            {pending ? "Recording…" : "Record as filed"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
