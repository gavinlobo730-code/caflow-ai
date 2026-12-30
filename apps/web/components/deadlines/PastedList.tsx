"use client";

/**
 * PastedList — a list of reference numbers copied from a spreadsheet, read against the page (POST-B-328).
 *
 * READING RECORDS NOTHING. The server says which return each line is about, which number and which day; every line is then recorded by its own press, with what it will record in
 * sight. A line that could not be told is shown with the reason and is not used. CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
 */
import { useRef, useState } from "react";
import { readReferences, recordOne, type DeskKind, type DeskPeriod, type KeptFiling, type PastedReference, type PastedReferences } from "@/lib/api/returnsDesk";
import { REFERENCE_WORDS } from "@/components/deadlines/words";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Textarea } from "@/components/ui/field";

interface LineState { busy?: boolean; done?: boolean; error?: string }

export function PastedList({ kind, at, periodLabel, onRecorded, onClose }: {
  kind: DeskKind;
  at: DeskPeriod;
  periodLabel: string;
  onRecorded: (note: string | null) => void;
  onClose: () => void;
}) {
  const words = REFERENCE_WORDS[kind];
  const [text, setText] = useState("");
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [read, setRead] = useState<PastedReferences | null>(null);
  const [lines, setLines] = useState<Record<string, LineState>>({});
  const kept = useRef<Record<string, KeptFiling>>({});
  const busy = Object.values(lines).some((l) => l.busy);
  const found = read?.found ?? [], notUsed = read?.not_used ?? [];

  async function readList() {
    setReading(true); setError(null);
    try {
      const res = await readReferences(kind, at, text);
      if (!res?.success) throw new Error(res?.error ?? "The list was not read.");
      setRead(objectWithLists<PastedReferences>(res.data, "found", "not_used"));
      setLines({});
    } catch (e) {
      setError(failureSentence(e, "The list could not be read.", "read"));
    } finally {
      setReading(false);
    }
  }

  async function record(line: PastedReference) {
    const key = line.row.key;
    setLines((s) => ({ ...s, [key]: { busy: true } }));
    try {
      const note = await recordOne(kind, line.row, { reference: line.reference, on: line.filed_on, form: line.form }, (kept.current[key] ??= { id: null }));
      setLines((s) => ({ ...s, [key]: { done: true } }));
      onRecorded(note);
    } catch (e) {
      setLines((s) => ({ ...s, [key]: { error: failureSentence(e, "The filing was not recorded.", "write") } }));
    }
  }

  return (
    <Modal title="Paste a list of reference numbers" note={periodLabel} maxWidthClass="max-w-3xl" onClose={() => { if (!busy) onClose(); }}>
      <div className="space-y-3">
        <Field label="One return on each line" hint={`Copy the rows from a spreadsheet: ${words.example}. The order does not matter, and reading the list records nothing.`}>
          <Textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
        </Field>
        <div className="flex justify-end gap-2">
          {!read && <Button type="button" variant="outline" size="sm" disabled={busy} onClick={onClose}>Close</Button>}
          <Button type="button" variant={read ? "outline" : "default"} size="sm" disabled={reading || text.trim() === ""} onClick={readList}>{reading ? "Reading…" : read ? "Read it again" : "Read the list"}</Button>
        </div>
        {error && <Callout tone="problem">{error}</Callout>}
        {found.length > 0 && (
          <div>
            <h3 className="mb-1 text-xs font-semibold text-ps-ink">{found.length} {found.length === 1 ? "line is" : "lines are"} understood. Record each one:</h3>
            <ul className="divide-y divide-ps-border rounded-md border border-ps-border">
              {found.map((line) => {
                const state = lines[line.row.key] ?? {};
                return (
                  <li key={line.row.key} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-xs">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-ps-ink">{line.row.client_name}</p>
                      <p className="text-ps-label">{[line.row.form_choices ? line.form : line.row.form_label, line.row.gstin ?? line.row.company_name].filter(Boolean).join(" · ")}</p>
                      {state.error && <p role="alert" className="mt-0.5 text-state-problem">{state.error}</p>}
                    </div>
                    <p className="text-ps-body"><span className="font-mono">{line.reference}</span>, filed {formatDate(line.filed_on)}</p>
                    {state.done ? <span role="status" className="w-32 text-right font-medium text-state-ready">Recorded</span> : (
                      <Button type="button" size="sm" className="w-32" disabled={state.busy} onClick={() => record(line)} aria-label={`Record the return of ${line.row.client_name ?? "this client"} as filed`}>
                        {state.busy ? "Recording…" : "Record as filed"}
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        )}
        {notUsed.length > 0 && (
          <div>
            <h3 className="mb-1 text-xs font-semibold text-ps-ink">Not used</h3>
            <ul className="space-y-1 text-xs">
              {notUsed.map((n, i) => (
                <li key={`${i}-${n.line}`} className="rounded-md bg-ps-bg px-3 py-1.5"><span className="break-all font-mono text-2xs text-ps-label">{n.line}</span><span className="block text-ps-body">{n.said}</span></li>
              ))}
            </ul>
          </div>
        )}
        {read && (
          <div className="flex justify-end pt-1">
            <Button type="button" variant="outline" size="sm" disabled={busy} onClick={onClose}>Close</Button>
          </div>
        )}
      </div>
    </Modal>
  );
}
