"use client";

/**
 * MONEY PAID TO SOMEBODY WHO HAS ALREADY LEFT (POST-B-166): worked out first, then recorded. The tax is the server's, on everything the year has paid them; the
 * payment goes into the books, the quarter's TDS statement of the day it is paid and the year's salary statement.
 */
import { useState } from "react";
import { api, type AfterLeavingResult } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate } from "@/lib/dates/format";
import { useDirtyFields, useReportDirty } from "@/lib/forms/useDirtyFields";
import { formatPaise } from "@/lib/money/format";
import { unreadableBoxesSentence } from "@/lib/money/rupeeInput";
import { inLieuBoxes, inLieuPayload, NEW_IN_LIEU_LINE, type InLieuLine } from "@/lib/payroll/inLieu";
import { Button } from "@/components/ui/button";
import { Callout, GapList } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { InLieuLines } from "@/components/payroll/InLieuLines";

const FIELD = "border border-ps-border rounded-lg px-2 py-1.5 text-xs outline-none focus:border-brand w-full mt-1";
const LABEL = "text-2xs text-ps-label block";

export function PaidAfterLeaving({ employeeId, name, clientId, canFinalize, onDirtyChange }: {
  employeeId: string; name: string; clientId: string; canFinalize: boolean; onDirtyChange: (dirty: boolean) => void;
}) {
  const [paidOn, setPaidOn] = useState("");
  const [leftOn, setLeftOn] = useState("");
  const [lines, setLines] = useState<InLieuLine[]>([NEW_IN_LIEU_LINE]);
  const [result, setResult] = useState<AfterLeavingResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();
  const dates = useDateProblems();
  const { dirty, markSaved } = useDirtyFields({ paidOn, leftOn, lines });
  useReportDirty(onDirtyChange, dirty);

  async function send(record: boolean) {
    if (dates.first) { dates.refuseWith(setErr); return; }
    const unreadable = unreadableBoxesSentence(inLieuBoxes(lines));
    if (unreadable) { setErr(unreadable); return; }
    const body = { client_id: clientId, paid_on: paidOn, leaving_date: leftOn || null, payments: inLieuPayload(lines) };
    setBusy(true); setErr(null); setDone(null);
    try {
      const res = record ? await api.payroll.recordPaidAfterLeaving(employeeId, body) : await api.payroll.previewPaidAfterLeaving(employeeId, body);
      const read = res.success ? objectWithLists<AfterLeavingResult>(res.data, "components") : null;
      if (!read) throw new Error(res.error ?? "That did not compute.");
      setResult(read);
      if (record) { setDone(`Recorded. ${name} is paid ${formatPaise(read.net_paid_paise ?? 0)} after tax.`); setLines([NEW_IN_LIEU_LINE]); setPaidOn(""); markSaved(); }
    } catch (e) {
      if (!record) setResult(null);
      setErr(failureSentence(e, record ? "That did not record." : "That did not compute.", record ? "write" : "read"));
    } finally { setBusy(false); }
  }

  async function record() {
    const sure = await confirmDialog({ title: `Record this payment to ${name}?`, confirmLabel: "Record it",
      message: "It deducts the tax, posts to the books and goes on the year's salary statement. It is corrected by a reversal, not by editing." });
    if (sure) await send(true);
  }

  return (
    <section aria-label="Pay somebody who has already left" className="rounded-xl border border-ps-border p-3 space-y-3">
      <div>
        <h3 className="text-xs font-semibold text-ps-ink">Pay {name} after leaving</h3>
        <p className="text-3xs text-ps-hint mt-0.5">For anything paid once their settlement is done, such as a bonus decided later or pay that was held back.</p>
      </div>
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Paid on
          <DateInput id="after-leaving-paid-on" value={paidOn} onChange={setPaidOn} onStateChange={dates.watch("paid-on", "Paid on")} className={FIELD} />
        </label>
        <label className={LABEL}>Last working day
          <DateInput id="after-leaving-left-on" value={leftOn} onChange={setLeftOn} onStateChange={dates.watch("left-on", "Last working day")} className={FIELD} />
          <span className="text-3xs text-ps-hint">Only if their settlement was not recorded here.</span>
        </label>
      </div>
      <InLieuLines lines={lines} door="after_leaving" onChange={(next) => { setLines(next); setResult(null); }} />
      <Button size="sm" flight={flight} onClick={() => send(false)} disabled={busy || !paidOn}>{busy ? "Working…" : "Work out the tax"}</Button>
      {err && <Callout tone="problem">{err}</Callout>}
      {done && <p className="text-xs px-3 py-2 rounded-lg bg-state-ready-surface text-state-ready">{done}</p>}
      {result && (
        <div className="space-y-2">
          <dl className="grid grid-cols-[1fr_max-content] gap-x-4 gap-y-1 text-2xs tabular-nums text-ps-body">
            {result.components.map((c, i) => (
              <div key={i} className="contents"><dt>{c.label} ({c.statute})</dt><dd className="text-right">{formatPaise(c.gross_paise)}</dd></div>
            ))}
            <dt>Tax to deduct, on the year {result.financial_year}</dt><dd className="text-right">{formatPaise(result.tds_paise ?? 0)}</dd>
            <dt className="font-semibold text-ps-ink">Paid on {formatDate(result.paid_on)}</dt>
            <dd className="text-right font-semibold text-ps-ink">{formatPaise(result.net_paid_paise ?? 0)}</dd>
          </dl>
          <GapList gaps={result.gaps ?? []} tone="withheld" title="What this rests on" />
          {(result.problems ?? []).map((p, i) => <p key={i} className="text-2xs text-state-problem">{p}</p>)}
          {!done && (canFinalize
            ? <Button size="sm" flight={flight} onClick={() => record()} disabled={busy}>Record the payment</Button>
            : <p className="text-2xs text-ps-hint">Recording it needs payroll finalise rights. This is the computation only.</p>)}
        </div>
      )}
    </section>
  );
}
