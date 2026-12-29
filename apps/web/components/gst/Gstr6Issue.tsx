"use client";

/** The month's Input Service Distributor invoices and credit notes: what is ready to go, and what has gone (Rule 54(1)). Issued together, and taken back together while the return is not filed. */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Field } from "@/components/ui/field";
import type { Gstr6Part } from "@/components/gst/Gstr6Panel";
import { failureSentence } from "@/lib/api/failureSentence";
import { isdApi, type Heads, type IsdPaper } from "@/lib/api/isd";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { dayToOffer, headsInWords } from "@/lib/gst/isdMonth";

const NOT_ISSUED = "Nothing was issued.";

function Credit({ eligible, ineligible }: { eligible: Heads; ineligible: Heads }) {
  const off = headsInWords(ineligible);
  return <>{headsInWords(eligible) || (off ? "" : "Nil")}{off && <span className="block text-2xs text-ps-label">Not eligible: {off}</span>}</>;
}

export function Gstr6Issue({ clientId, month, mayWrite, also, onDone, onProblem }: Gstr6Part) {
  const [day, setDay] = useState(() => dayToOffer(month.period, todayIstISO()));
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const waiting = month.lines.filter((ln) => ln.state === "waiting" && !ln.earlier).length;
  const anything = month.to_issue.length > 0 || also.size > 0;
  const here = { client_id: clientId, gstin: month.gstin, period: month.period };

  async function issue() {
    onProblem(null);
    if (dates.first) { dates.refuseWith(onProblem); return; }
    if (!day) { onProblem("Enter the date of the documents."); return; }
    try {
      const res = await isdApi.issue({ ...here, dated: day, also: [...also] });
      if (!res.success || !res.data) { onProblem(res.error ?? NOT_ISSUED); return; }
      await onDone(`Issued: ${res.data.documents.map((d) => d.document_no).join(", ")}.`);
    } catch (e) { onProblem(failureSentence(e, NOT_ISSUED, "write")); }
  }

  async function takeBack() {
    if (!(await confirmDialog({ title: `Take back ${month.month}'s documents?`, confirmLabel: "Take them back",
      message: "All of them are cancelled together, and the services wait to be shared again. Their numbers are not used again. Tell any office that already has its copy." }))) return;
    onProblem(null);
    try {
      const res = await isdApi.takeBack(here);
      if (!res.success || !res.data) { onProblem(res.error ?? "Nothing was taken back."); return; }
      await onDone(`Taken back: ${res.data.documents.join(", ")}.`);
    } catch (e) { onProblem(failureSentence(e, "Nothing was taken back.", "write")); }
  }

  async function open(p: IsdPaper) {
    onProblem(null);
    try { await isdApi.documentPdf(clientId, p.id, p.document_no); } catch (e) { onProblem(failureSentence(e, "The document could not be downloaded.")); }
  }

  return (
    <section aria-label="Documents" className="space-y-2">
      <h4 className="text-xs font-semibold text-ps-ink">3. The documents</h4>
      {!anything && month.documents.length === 0 && <p className="text-xs text-ps-label">{waiting > 0 ? `Nothing is ready yet: ${waiting} ${waiting === 1 ? "service waits" : "services wait"} for an answer above.` : `Nothing to send out in ${month.month}.`}</p>}
      {anything && !month.filed && (
        <div className="space-y-2 rounded-lg border border-ps-border bg-ps-bg p-3">
          <p className="text-xs font-medium text-ps-ink">Ready to issue</p>
          {month.to_issue.map((p) => <p key={`${p.recipient}-${p.kind}-${p.form_table}`} className="text-xs text-ps-body">{p.kind === "invoice" ? "Invoice" : "Credit note"} to {p.name}: <Credit eligible={p.eligible} ineligible={p.ineligible} /></p>)}
          {also.size > 0 && <p className="text-xs text-ps-label">With {also.size} from earlier months, ticked above.</p>}
          {waiting > 0 && <p className="text-xs text-state-attention">{waiting} more {waiting === 1 ? "service waits" : "services wait"} for an answer. {waiting === 1 ? "It" : "They"} can go out later this month or in a later one.</p>}
          {mayWrite && (
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Date of the documents" size="sm" className="w-44">
                <DateInput id={`isd-issue-dated-${month.gstin}`} aria-label="Date of the documents" value={day} onChange={setDay} notAfter={todayIstISO()} onStateChange={dates.watch("day", "Date of the documents", { afterMax: true })} className="w-full rounded-lg border border-ps-border bg-white px-2.5 py-[7px] text-xs" />
              </Field>
              <Button size="sm" flight={flight} onClick={issue}>Issue the documents</Button>
            </div>
          )}
        </div>
      )}
      {month.documents.length > 0 && (
        <>
          <div className="overflow-x-auto rounded-lg border border-ps-border">
            <table className="w-full text-xs">
              <thead><tr className="bg-ps-bg text-left text-ps-label">
                <th scope="col" className="px-3 py-2 font-semibold">Number</th><th scope="col" className="px-3 py-2 font-semibold">To</th><th scope="col" className="px-3 py-2 font-semibold">Credit</th>
                <th scope="col" className="px-3 py-2 text-right font-semibold"><span className="sr-only">Download</span></th>
              </tr></thead>
              <tbody className="divide-y divide-ps-border">
                {month.documents.map((p) => (
                  <tr key={p.id} className="align-top">
                    <td className="px-3 py-2 font-mono text-ps-ink">{p.document_no}<span className="block font-sans text-2xs text-ps-label">{p.kind === "invoice" ? "Invoice" : `Credit note on ${p.against_no ?? "an earlier invoice"}`}, {formatDate(p.document_date)}</span></td>
                    <td className="px-3 py-2 text-ps-body">{p.name}</td><td className="px-3 py-2 text-ps-body"><Credit eligible={p.eligible} ineligible={p.ineligible} /></td>
                    <td className="px-3 py-2 text-right"><Button variant="plain" size="none" flight={flight} aria-label={`Download ${p.document_no}`} className="text-2xs text-link hover:underline" onClick={() => open(p)}>Download</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {mayWrite && !month.filed && <Button size="sm" variant="outline" flight={flight} onClick={takeBack}>Take these back</Button>}
        </>
      )}
    </section>
  );
}
