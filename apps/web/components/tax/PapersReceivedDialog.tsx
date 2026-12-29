"use client";

/**
 * PapersReceivedDialog — say the day a client's income-tax papers for a year were all in hand, or take that back (POST-A-068).
 *
 * It is a person's word and moves no return: a client nobody has said it of is "not said", which is not the same as papers missing. The day,
 * the length of the note and who may say it are the server's to judge, and its sentence is shown as written. Nothing is filed or sent.
 */
import { useState } from "react";
import { api, type ItrSeasonRow } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input } from "@/components/ui/field";

export function PapersReceivedDialog({ financialYear, row, onClose, onSaved }: {
  financialYear: string;
  row: ItrSeasonRow;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [day, setDay] = useState(row.papers?.received_on ?? todayIstISO());
  const [note, setNote] = useState(row.papers?.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();

  async function save(receivedOn: string | null) {
    if (receivedOn !== null && dates.first) { dates.refuseWith(setError); return; }
    setBusy(true); setError(null);
    try {
      const res = await api.itrSeason.papers({
        client_id: row.client_id, financial_year: financialYear, received_on: receivedOn, note: receivedOn === null ? null : note.trim() || null,
      });
      if (!res?.success) throw new Error(res?.error ?? "The server refused it.");
      onSaved();
    } catch (e) {
      setError(failureSentence(e, "This could not be saved.", "write"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="Papers in hand" note={`${row.client_name ?? "This client"}, FY ${financialYear}`} maxWidthClass="max-w-md"
      onClose={() => { if (!busy) onClose(); }}>
      <div className="space-y-3">
        <p className="text-xs text-ps-body">
          The day everything needed for this client&apos;s return was with you. It is a note for the season&apos;s list: no return changes status.
        </p>
        <div>
          <label htmlFor="papers-in-hand-on" className="mb-1 block text-xs font-medium text-ps-label">Papers in hand on</label>
          <DateInput className="py-1.5 w-auto" id="papers-in-hand-on" value={day} onChange={setDay} onStateChange={dates.watch("papers", "Papers in hand on", { afterMax: true })}
            max={todayIstISO()} notAfter={todayIstISO()} refuseAfterMax />
        </div>
        <Field label="Note" hint="For example, what came late. Up to 500 characters.">
          <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} autoComplete="off" />
        </Field>
        {error && <Callout tone="problem">{error}</Callout>}
        <div className="flex flex-wrap justify-end gap-2 pt-1">
          {row.papers && (
            <Button type="button" variant="plain" size="none" disabled={busy} onClick={() => save(null)}
              className="mr-auto text-xs px-3 py-1.5 text-ps-body underline disabled:opacity-50">
              Take it back
            </Button>
          )}
          <button type="button" disabled={busy} onClick={onClose} className="text-xs px-3 py-1.5 border border-ps-border rounded-md hover:bg-ps-muted bg-white">
            Cancel
          </button>
          <Button type="button" variant="plain" size="none" disabled={busy || day === ""} onClick={() => save(day)}
            className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-md hover:bg-gold-hover disabled:opacity-50">
            {busy ? "Saving…" : "Save"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
