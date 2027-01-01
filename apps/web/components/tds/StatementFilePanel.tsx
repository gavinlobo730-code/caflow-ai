"use client";

/**
 * The TDS statement file (POST-B-132): the text file the Income-tax Department's own utility checks, built by the server from the statement on this
 * screen. It asks the few things no posted document says (who signs, whether an earlier statement was furnished), shows what stops the file when it
 * cannot be built whole, and hands over the file. Every rule and every sentence about the statement is the server's.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. The file is downloaded; nothing is transmitted.
 */
import { useEffect, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { triggerDownload } from "@/lib/data/gst";
import {
  askedOf, buildTdsStatementFile, fetchTdsStatementFileDetails, saveTdsSignatory, saveTdsSupplierAnswers,
  type TdsFilingAnswers, type TdsSignatory, type TdsStatementAsk, type TdsStatementFile, type TdsStatementFileDetails, type TdsSupplierAnswers, type TdsSupplierAsk,
} from "@/lib/data/tdsStatementFile";

const NOBODY: TdsSignatory = {
  name: "", designation: "", pan: "", address: "", city: "", state: "", pincode: "", email: "", mobile: "", deductor_category: null,
};
const UNANSWERED: TdsFilingAnswers = { filed_before: null, previous_token: "", deductor_moved: null, responsible_moved: null };

const said = (e: unknown, otherwise: string) => (e instanceof Error ? e.message : otherwise);

function YesNo({ legend, value, onChange }: { legend: string; value: boolean | null; onChange: (v: boolean) => void }) {
  const name = useId();
  return (
    <fieldset className="text-sm text-ps-body">
      <legend className="text-xs font-medium text-ps-label mb-1">{legend}</legend>
      <div className="flex gap-4">
        {([["Yes", true], ["No", false]] as const).map(([label, v]) => (
          <label key={label} className="inline-flex items-center gap-1.5">
            <input type="radio" name={name} checked={value === v} onChange={() => onChange(v)} /> {label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function PersonForm({ details, clientId, onSaved, onCancel }: {
  details: TdsStatementFileDetails; clientId: string; onSaved: (p: TdsSignatory) => void; onCancel?: () => void;
}) {
  const [person, setPerson] = useState<TdsSignatory>(details.person ?? NOBODY);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = useId();
  const box = (key: Exclude<keyof TdsSignatory, "deductor_category">, label: string, hint?: string, more?: { inputMode?: "numeric" | "email"; maxLength?: number }) => (
    <Field label={label} htmlFor={`${id}-${key}`} hint={hint} size="sm">
      <Input id={`${id}-${key}`} size="sm" value={person[key]} {...more} onChange={(e) => setPerson((p) => ({ ...p, [key]: e.target.value }))} />
    </Field>
  );

  async function save() {
    setSaving(true);
    setError(null);
    try {
      onSaved(await saveTdsSignatory(clientId, person));
    } catch (e) {
      setError(said(e, "The details were not saved."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-3">
      <p className="text-xs text-ps-body">
        The statement names the person responsible for {details.form === "143" ? "collecting" : "deducting"} tax. It is asked once for each client, and every box is one the Department makes compulsory.
      </p>
      <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
        {box("name", "Name", undefined, { maxLength: 75 })}
        {box("designation", "Designation", "Such as Partner or Director", { maxLength: 20 })}
        {box("pan", "Their own PAN", undefined, { maxLength: 10 })}
        {box("address", "Address", "Up to 100 letters", { maxLength: 100 })}
        {box("city", "City or district", undefined, { maxLength: 25 })}
        <Field label="State" htmlFor={`${id}-state`} size="sm">
          <Select id={`${id}-state`} size="sm" value={person.state} onChange={(e) => setPerson((p) => ({ ...p, state: e.target.value }))}>
            <option value="">Choose</option>
            {details.states.map((s) => <option key={s}>{s}</option>)}
          </Select>
        </Field>
        {box("pincode", "Pincode", undefined, { inputMode: "numeric", maxLength: 6 })}
        {box("email", "Email", undefined, { inputMode: "email", maxLength: 75 })}
        {box("mobile", "Mobile number", "Ten digits", { inputMode: "numeric" })}
        <Field label="The client is a" htmlFor={`${id}-kind`} size="sm">
          <Select id={`${id}-kind`} size="sm" value={person.deductor_category ?? details.category_from_record ?? ""}
            onChange={(e) => setPerson((p) => ({ ...p, deductor_category: e.target.value || null }))}>
            {!details.category_from_record && <option value="">Choose</option>}
            {details.categories.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
          </Select>
        </Field>
      </div>
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      <div className="flex gap-2">
        <Button size="sm" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save these details"}</Button>
        {onCancel && <Button size="sm" variant="outline" onClick={onCancel} disabled={saving}>Cancel</Button>}
      </div>
    </div>
  );
}

function SupplierQuestions({ ask, clientId, onSaved }: { ask: TdsSupplierAsk; clientId: string; onSaved: () => void }) {
  const [answers, setAnswers] = useState<TdsSupplierAnswers>({ status: null, opts_out: null, grossed_up: null });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = useId();
  const answered = ask.asks.every((k) => answers[k] !== null);

  async function save() {
    setSaving(true);
    setError(null);
    try {
      await saveTdsSupplierAnswers(clientId, ask, answers);
      onSaved();
    } catch (e) {
      setError(said(e, "The answers were not saved."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="rounded border border-ps-border px-3 py-2 space-y-2" role="group" aria-label={`About ${ask.name}`}>
      <p className="font-medium text-ps-ink">{ask.name}</p>
      {ask.asks.includes("status") && (
        <Field label="What kind of person are they?" htmlFor={`${id}-status`} className="max-w-xs" size="sm">
          <Select id={`${id}-status`} size="sm" value={answers.status ?? ""} onChange={(e) => setAnswers((a) => ({ ...a, status: e.target.value ? Number(e.target.value) : null }))}>
            <option value="">Choose</option>
            {ask.statuses.map((s) => <option key={s.code} value={s.code}>{s.label}</option>)}
          </Select>
        </Field>
      )}
      {ask.asks.includes("opts_out") && (
        <YesNo legend="Have they opted out of the new tax regime in India?" value={answers.opts_out} onChange={(v) => setAnswers((a) => ({ ...a, opts_out: v }))} />
      )}
      {ask.asks.includes("grossed_up") && (
        <YesNo legend="Does the client bear the tax, so that the amount paid was grossed up?" value={answers.grossed_up}
          onChange={(v) => setAnswers((a) => ({ ...a, grossed_up: v }))} />
      )}
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      <Button size="sm" variant="outline" onClick={save} disabled={saving || !answered}>{saving ? "Saving…" : `Save for this ${ask.customer_id ? "customer" : "supplier"}`}</Button>
    </div>
  );
}

function Outcome({ file }: { file: TdsStatementFile }) {
  if (!file.text || !file.filename) {
    return (
      <div role="status" className="bg-state-attention-surface border border-state-attention-border rounded px-3 py-2 text-xs text-state-attention space-y-1">
        <p className="font-medium">The file is not ready yet. A statement with something missing is rejected whole, so this has to be settled first:</p>
        <ul className="list-disc pl-5 space-y-1">{file.stops.map((s) => <li key={s}>{s}</li>)}</ul>
      </div>
    );
  }
  const { text, filename } = file;
  return (
    <div role="status" className="space-y-2 text-xs text-ps-body">
      <p>
        {file.rows} {file.form === "143" ? "invoice" : "payee"} {file.rows === 1 ? "row" : "rows"} under {file.challans} {file.challans === 1 ? "challan" : "challans"}.{" "}
        {file.checked_as_far_as}
      </p>
      {file.notes.length > 0 && <ul className="list-disc pl-5 space-y-1">{file.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      <Button size="sm" onClick={() => triggerDownload(text, filename, "text/plain")}>Download {filename}</Button>
    </div>
  );
}

export function StatementFilePanel({ clientId, financialYear, quarter, returnType }: {
  clientId: string; financialYear: string; quarter: TdsStatementAsk["quarter"]; returnType: TdsStatementAsk["return_type"];
}) {
  const [details, setDetails] = useState<TdsStatementFileDetails | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [answers, setAnswers] = useState<TdsFilingAnswers>(UNANSWERED);
  const [preparing, setPreparing] = useState(false);
  const [anotherToken, setAnotherToken] = useState(false);
  const [file, setFile] = useState<TdsStatementFile | null>(null);

  useEffect(() => {
    let live = true;
    setDetails(null); setError(null); setFile(null); setEditing(false); setAnswers(UNANSWERED); setAnotherToken(false);
    fetchTdsStatementFileDetails({ client_id: clientId, financial_year: financialYear, quarter, return_type: returnType })
      .then((d) => { if (live) setDetails(d); })
      .catch((e: unknown) => { if (live) setError(said(e, "Could not read who signs this statement.")); });
    return () => { live = false; };
  }, [clientId, financialYear, quarter, returnType]);

  const answer = (part: Partial<TdsFilingAnswers>) => { setAnswers((a) => ({ ...a, ...part })); setFile(null); };

  async function prepare() {
    setPreparing(true);
    setError(null);
    setFile(null);
    try {
      setFile(await buildTdsStatementFile({ client_id: clientId, financial_year: financialYear, quarter, return_type: returnType }, answers));
    } catch (e) {
      setError(said(e, "The statement file could not be prepared."));
    } finally {
      setPreparing(false);
    }
  }

  // The others keep what has been chosen for them; the file is prepared again once the last one is answered.
  function settled(who: string) {
    const left = (file?.asks ?? []).filter((a) => askedOf(a) !== who);
    if (left.length === 0) void prepare();
    else setFile((f) => (f ? { ...f, asks: left } : f));
  }

  if (!details) {
    return error
      ? <p role="alert" className="text-xs text-state-problem">{error}</p>
      : <LoadingRegion label="Reading who signs this statement"><SkeletonText lines={2} /></LoadingRegion>;
  }
  if (!details.built) return null;
  const { person, last_furnished: last } = details;
  return (
    <section aria-label="Statement file" className="rounded border border-ps-border bg-white px-3 py-3 text-sm space-y-3">
      <h4 className="font-semibold text-ps-ink">The Form {details.form} file for the Department&apos;s utility</h4>
      {!person || editing ? (
        <PersonForm details={details} clientId={clientId}
          onSaved={(p) => { setDetails({ ...details, person: p }); setEditing(false); setFile(null); }}
          onCancel={person ? () => setEditing(false) : undefined} />
      ) : (
        <>
          <p className="text-ps-body">
            Signed by <strong>{person.name}</strong>, {person.designation}.{" "}
            <button type="button" onClick={() => setEditing(true)} className="text-brand underline">Change</button>
          </p>
          {last ? (
            <p className="text-xs text-ps-body">
              The last Form {details.form} recorded here as filed is {last.quarter} of FY {last.financial_year}
              {last.token ? `, PRN ${last.token}` : ", with no receipt number"}. The statement names it as the one before this.{" "}
              {!anotherToken && (
                <button type="button" onClick={() => setAnotherToken(true)} className="text-brand underline">A later one was furnished elsewhere</button>
              )}
            </p>
          ) : (
            <YesNo legend={`Was a Form ${details.form} statement furnished for an earlier quarter?`} value={answers.filed_before}
              onChange={(v) => answer({ filed_before: v })} />
          )}
          {(last ? anotherToken || last.token.length !== 15 : answers.filed_before) && (
            <Field label="Its 15-digit provisional receipt number (PRN)" htmlFor="tds-previous-token" className="max-w-xs" size="sm">
              <Input id="tds-previous-token" size="sm" inputMode="numeric" maxLength={15} value={answers.previous_token}
                onChange={(e) => answer({ previous_token: e.target.value, ...(last ? { filed_before: true } : {}) })} />
            </Field>
          )}
          {details.asks_about_addresses && (
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              <YesNo legend="Has the client's address changed since the last statement?" value={answers.deductor_moved} onChange={(v) => answer({ deductor_moved: v })} />
              <YesNo legend="Has the signing person's address changed?" value={answers.responsible_moved} onChange={(v) => answer({ responsible_moved: v })} />
            </div>
          )}
          {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
          <Button size="sm" onClick={prepare} disabled={preparing}>{preparing ? "Preparing…" : "Prepare the file"}</Button>
          {file && <Outcome file={file} />}
          {(file?.asks ?? []).map((a) => <SupplierQuestions key={askedOf(a)} ask={a} clientId={clientId} onSaved={() => settled(askedOf(a))} />)}
        </>
      )}
    </section>
  );
}
