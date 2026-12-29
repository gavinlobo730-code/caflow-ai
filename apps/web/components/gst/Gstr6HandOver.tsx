"use client";

/** Credit that is not the distributor's yet: reverse-charge services of its own State, handed over on a Rule 54(1A) invoice (POST-B-102). */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Field } from "@/components/ui/field";
import type { Gstr6Part } from "@/components/gst/Gstr6Panel";
import { failureSentence } from "@/lib/api/failureSentence";
import { isdApi, type IsdLine, type ToPass } from "@/lib/api/isd";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { dayToOffer } from "@/lib/gst/isdMonth";
import { formatPaise } from "@/lib/money/format";

const NOT_PASSED = "The credit was not passed over.";

export function Gstr6HandOver({ clientId, month, mayWrite, onDone, onProblem }: Gstr6Part) {
  const [day, setDay] = useState(() => dayToOffer(month.period, todayIstISO()));
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const over = month.lines.filter((ln) => ln.kind === "transfer" || ln.kind === "transfer_back");
  if (month.to_pass.length + over.length === 0) return null;

  async function pass(row: ToPass) {
    onProblem(null);
    if (dates.first) { dates.refuseWith(onProblem); return; }
    if (!day) { onProblem("Enter the date of the document."); return; }
    try {
      const res = await isdApi.pass({ client_id: clientId, gstin: month.gstin, source_kind: row.source_kind, source_id: row.source_id, dated: day });
      if (!res.success || !res.data) { onProblem(res.error ?? NOT_PASSED); return; }
      await onDone(`${res.data.document_no} passes the credit of ${row.number} to the distributor. It goes in the GSTR-1 of ${row.from_gstin} for the month it is dated in. Now say who used it.`);
    } catch (e) { onProblem(failureSentence(e, NOT_PASSED, "write")); }
  }

  async function takeBack(line: IsdLine) {
    onProblem(null);
    try {
      const res = await isdApi.takeBackPassed(clientId, line.id);
      if (!res.success) { onProblem(res.error ?? "It was not taken back."); return; }
      await onDone(`${line.number} is taken back.`);
    } catch (e) { onProblem(failureSentence(e, "It was not taken back.", "write")); }
  }

  async function open(line: IsdLine) {
    onProblem(null);
    try { await isdApi.passedPdf(clientId, line.id, line.number); } catch (e) { onProblem(failureSentence(e, "The document could not be downloaded.")); }
  }

  return (
    <section aria-label="Credit from reverse charge" className="space-y-2">
      <h4 className="text-xs font-semibold text-ps-ink">Services on reverse charge</h4>
      {month.to_pass.length > 0 && (
        <>
          <p className="max-w-prose text-xs text-ps-label">These were paid on reverse charge by the client&apos;s registration in {month.state}. If they served other offices too, pass their credit to the distributor to share.</p>
          {mayWrite && <Field label="Date of the document" size="sm" className="w-44">
            <DateInput id={`isd-pass-dated-${month.gstin}`} aria-label="Date of the document" value={day} onChange={setDay} notAfter={todayIstISO()} onStateChange={dates.watch("day", "Date of the document", { afterMax: true })} className="w-full rounded-lg border border-ps-border px-2.5 py-[7px] text-xs" />
          </Field>}
          <div className="overflow-x-auto rounded-lg border border-ps-border">
            <table className="w-full text-xs">
              <thead><tr className="bg-ps-bg text-left text-ps-label">
                <th scope="col" className="px-3 py-2 font-semibold">Bill</th><th scope="col" className="px-3 py-2 font-semibold">Supplier</th>
                <th scope="col" className="px-3 py-2 text-right font-semibold">Credit</th><th scope="col" className="px-3 py-2 text-right font-semibold"><span className="sr-only">Pass it over</span></th>
              </tr></thead>
              <tbody className="divide-y divide-ps-border">
                {month.to_pass.map((row) => (
                  <tr key={row.source_id}>
                    <td className="px-3 py-2 text-ps-ink">{row.number}<span className="text-ps-label">, {formatDate(row.dated)}</span>{row.source_kind === "purchase_return" && <span className="block text-2xs text-ps-label">Supplier&apos;s credit note</span>}</td>
                    <td className="px-3 py-2 text-ps-body">{row.supplier}</td><td className="px-3 py-2 text-right tabular-nums">{formatPaise(row.credit_paise)}</td>
                    <td className="px-3 py-2 text-right">{mayWrite && <Button size="sm" variant="outline" flight={flight} aria-label={`Pass the credit of ${row.number} to the distributor`} onClick={() => pass(row)}>Pass it over</Button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {over.map((ln) => (
        <p key={ln.id} className="flex flex-wrap items-center gap-3 text-xs text-ps-body">
          <span>{ln.number}, {formatDate(ln.dated)}: {ln.supplier}</span>
          <Button variant="plain" size="none" flight={flight} className="text-2xs text-link hover:underline" onClick={() => open(ln)}>Download</Button>
          {mayWrite && ln.state !== "distributed" && <Button variant="plain" size="none" flight={flight} className="text-2xs text-link hover:underline" onClick={() => takeBack(ln)}>Take back</Button>}
        </p>
      ))}
    </section>
  );
}
