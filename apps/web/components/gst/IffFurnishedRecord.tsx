"use client";

/**
 * Recording that a month was furnished through the Invoice Furnishing Facility, and what the quarter's file then leaves out (POST-A-850).
 *
 * The CA furnishes on the portal and records it here: the day, the documents that were in it (all of them unless some are unticked, because Rule
 * 59(2) lets a supplier choose), and the portal's reference if they have it. A record made by mistake is taken back with a reason; it stays on file.
 * Which documents there are, which are left out of the quarter's file and what is said about one changed since are the server's.
 */
import { useState } from "react";
import { api, type IffDocument, type IffFurnishedMonth, type IffQuarterFile } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatPaise } from "@/lib/money/format";
import { gstPeriodLabel } from "@/lib/gst/period";

export function IffFurnishedRecord({
  clientId, period, gstin, documents, furnished, onChanged,
}: {
  clientId: string;
  /** MMYYYY of the calendar month prepared. */
  period: string;
  gstin?: string;
  documents: IffDocument[];
  furnished: IffFurnishedMonth | null;
  /** Called after a record is made or taken back: the caller prepares the month again. */
  onChanged: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [left, setLeft] = useState<Set<string>>(new Set());
  const [on, setOn] = useState("");
  const [arn, setArn] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const dates = useDateProblems();
  const month = gstPeriodLabel(period);
  const chosen = documents.filter((d) => !left.has(d.key));

  function tick(key: string) {
    const next = new Set(left);
    if (next.has(key)) next.delete(key); else next.add(key);
    setLeft(next);
  }

  async function record() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!on) { setError("Enter the day it was furnished on the portal."); return; }
    if (chosen.length === 0) { setError("Choose at least one document that was furnished."); return; }
    setBusy(true);
    setError(null);
    try {
      const res = await api.iff.recordFurnished({
        client_id: clientId, period, ...(gstin ? { gstin } : {}), furnished_on: on, documents: chosen.map((d) => d.key),
        ...(arn.trim() ? { arn: arn.trim() } : {}),
      });
      if (!res.success) { setError(res.error ?? "Couldn't record the month as furnished."); return; }
      setOpen(false);
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't record the month as furnished.");
    } finally {
      setBusy(false);
    }
  }

  async function takeBack() {
    if (!furnished) return;
    if (reason.trim().length < 3) { setError("Say why the record is taken back."); return; }
    setBusy(true);
    setError(null);
    try {
      const res = await api.iff.takeBackFurnished(furnished.id, reason.trim());
      if (!res.success) { setError(res.error ?? "Couldn't take the record back."); return; }
      setOpen(false);
      setReason("");
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't take the record back.");
    } finally {
      setBusy(false);
    }
  }

  if (furnished) {
    return (
      <div className="space-y-2">
        <Callout tone="note" title={`${month} is recorded as furnished`}>
          {furnished.document_count} document{furnished.document_count === 1 ? "" : "s"} worth {formatPaise(furnished.value_paise)}, furnished on{" "}
          {formatDate(furnished.furnished_on)}{furnished.arn ? `, reference ${furnished.arn}` : ""}. The quarter&apos;s file leaves them out (CGST Rule 59(3)).
        </Callout>
        {furnished.notice && <Callout tone="attention">{furnished.notice}</Callout>}
        {!open ? (
          <button type="button" onClick={() => { setOpen(true); setError(null); }} className="text-xs text-link hover:underline">
            Take this record back
          </button>
        ) : (
          <div className="space-y-2 rounded-md border border-ps-border bg-ps-bg p-3">
            <label htmlFor={`iff-take-back-${period}`} className="block text-2xs text-ps-label">
              Why is it taken back? What was furnished on the portal is not changed by this.
            </label>
            <input id={`iff-take-back-${period}`} name={`iff-take-back-${period}`} autoComplete="off" maxLength={500} value={reason}
                   onChange={(e) => setReason(e.target.value)} className="w-full rounded border border-ps-border px-2 py-1 text-sm" />
            {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
            <div className="flex items-center gap-3">
              <Button variant="plain" size="none" spinner={false} flight={flight} type="button" onClick={() => takeBack()} disabled={busy}
                      className="text-xs text-state-problem hover:underline disabled:opacity-50">
                {busy ? "Saving…" : "Take it back"}
              </Button>
              <button type="button" onClick={() => setOpen(false)} disabled={busy} className="text-xs text-ps-body hover:underline">Keep it</button>
            </div>
          </div>
        )}
      </div>
    );
  }

  if (documents.length === 0) return null;
  if (!open) {
    return (
      <button type="button" onClick={() => { setOpen(true); setError(null); }} className="text-xs text-link hover:underline">
        Record {month} as furnished on the portal
      </button>
    );
  }
  return (
    <div className="space-y-3 rounded-md border border-ps-border bg-ps-bg p-3">
      <p className="text-xs text-ps-label">
        Do this after furnishing {month} on the portal. The quarter&apos;s file will leave these documents out. Untick any you did not furnish. Nothing is
        sent to the portal from here.
      </p>
      <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
        <div>
          <label htmlFor={`iff-furnished-on-${period}`} className="block text-2xs text-ps-label">Furnished on</label>
          <DateInput id={`iff-furnished-on-${period}`} aria-label="Furnished on" value={on} onChange={setOn} notAfter={todayIstISO()}
                     onStateChange={dates.watch("furnished-on", "Furnished on", { afterMax: true })}
                     className="mt-0.5 w-full rounded border border-ps-border px-2 py-1 text-sm" />
        </div>
        <div>
          <label htmlFor={`iff-arn-${period}`} className="block text-2xs text-ps-label">Portal reference (optional)</label>
          <input id={`iff-arn-${period}`} name={`iff-arn-${period}`} autoComplete="off" maxLength={50} value={arn} onChange={(e) => setArn(e.target.value)}
                 className="mt-0.5 w-full rounded border border-ps-border px-2 py-1 text-sm" />
        </div>
      </div>
      <fieldset className="max-h-56 space-y-1 overflow-y-auto rounded border border-ps-border bg-white p-2">
        <legend className="sr-only">Documents furnished</legend>
        {documents.map((d) => (
          <label key={d.key} className="flex items-center gap-2 text-xs text-ps-ink">
            <input type="checkbox" checked={!left.has(d.key)} onChange={() => tick(d.key)} />
            <span className="min-w-0 flex-1 truncate">{d.kind} {d.number}, {formatDate(d.date)}, {d.ctin}</span>
            <span className="font-mono">{formatPaise(d.value_paise)}</span>
          </label>
        ))}
      </fieldset>
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      <div className="flex items-center gap-3">
        <Button variant="plain" size="none" spinner={false} flight={flight} type="button" onClick={() => record()} disabled={busy}
                className="rounded bg-gold px-3 py-1.5 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
          {busy ? "Saving…" : `Record ${chosen.length} as furnished`}
        </Button>
        <button type="button" onClick={() => setOpen(false)} disabled={busy} className="text-xs text-ps-body hover:underline">Cancel</button>
      </div>
    </div>
  );
}

/** What the quarter's file leaves out, beside the quarter's own totals. Nothing for a month, or a quarter with nothing recorded. */
export function IffLeftOut({ file }: { file?: IffQuarterFile | null }) {
  if (!file) return null;
  const n = file.left_out.length;
  return (
    <Callout tone={file.changed_since.length > 0 ? "attention" : "note"} title={`${n} document${n === 1 ? "" : "s"} already furnished, left out of the file to upload`}>
      <p>
        Furnished for {file.months.map((m) => gstPeriodLabel(m.period)).join(" and ")} through the Invoice Furnishing Facility, so not furnished again in this
        return (CGST Rule 59(3)). The totals above are the whole quarter&apos;s. In the file: taxable {formatPaise(file.taxable_in_file_paise)}, tax{" "}
        {formatPaise(file.tax_in_file_paise)}. Tables 12 and 13 stay the whole quarter&apos;s, because the facility has neither.
      </p>
      {file.changed_since.length > 0 && (
        <ul className="mt-2 list-disc space-y-1 pl-4">
          {file.changed_since.map((c) => <li key={`${c.kind}-${c.reference_no}`}>{c.kind} {c.reference_no}: {c.reason}</li>)}
        </ul>
      )}
    </Callout>
  );
}
