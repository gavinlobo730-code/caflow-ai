"use client";

/** The services a distributor was billed for, who used each, and how its credit is shared (Rule 39(1)). A service nobody has answered for waits, and is never shared on a guess (POST-B-102). */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { Gstr6PutRight } from "@/components/gst/Gstr6PutRight";
import type { Gstr6Part } from "@/components/gst/Gstr6Panel";
import { failureSentence } from "@/lib/api/failureSentence";
import { isdApi, type IsdLine, type IsdRecipient } from "@/lib/api/isd";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";
import { headsInWords, headsTotal, usedByInWords } from "@/lib/gst/isdMonth";
import { formatPaise } from "@/lib/money/format";
import { useList } from "@/lib/table/useList";

const WHAT: Record<IsdLine["kind"], string> = {
  bill: "", transfer: "Passed over", price_increase: "Supplier's debit note", purchase_return: "Supplier's credit note", transfer_back: "Passed over, credit note", cancelled_bill: "Cancelled bill",
};
const NOT_SAVED = "Who used it was not saved.";

export function Gstr6Services(part: Gstr6Part) {
  const { clientId, month, mayWrite, also, onAlso, onDone, onProblem } = part;
  const [asking, setAsking] = useState<string | null>(null);
  const [righting, setRighting] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const offices = month.recipients;
  const list = useList(month.lines, {
    document: (l) => `${l.number} ${l.supplier}`, credit: (l) => headsTotal(l.eligible) + headsTotal(l.ineligible), used: (l) => usedByInWords(l.used_by, offices) ?? "Not said yet",
    goes: (l) => l.why ?? l.shares.map((s) => s.name).join(", "),
  });

  async function answer(line: IsdLine, recipients: string[]) {
    if (line.kind === "transfer_back" || line.kind === "cancelled_bill") return;          // these follow the document they answer and are never asked about
    onProblem(null);
    try {
      const res = await isdApi.usedBy({ client_id: clientId, gstin: month.gstin, source_kind: line.kind, source_id: line.id, to_all: recipients.length === 0, recipients });
      if (!res.success) { onProblem(res.error ?? NOT_SAVED); return; }
      setAsking(null);
      await onDone(`${line.number}: used by ${usedByInWords(recipients, offices)?.toLowerCase() === "everyone" ? "everyone" : usedByInWords(recipients, offices)}.`);
    } catch (e) { onProblem(failureSentence(e, NOT_SAVED, "write")); }
  }

  return (
    <section aria-label="Services received" className="space-y-2">
      <h4 className="text-xs font-semibold text-ps-ink">2. Services, and who used each</h4>
      {month.lines.length === 0 ? (
        <p className="text-xs text-ps-label">No service is billed to {month.gstin} in {month.month}. A bill is this registration&apos;s when it is chosen as &ldquo;Received under&rdquo; on the bill.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-ps-border">
          <ListSearch list={list} label="Search the services" of={clientId} />
          <table className="w-full text-xs">
            <thead><tr className="bg-ps-bg text-left text-ps-label">
              <SortTh list={list} by="document" className="px-3 py-2 text-left font-semibold">Document</SortTh><SortTh list={list} by="credit" className="px-3 py-2 text-right font-semibold">Credit</SortTh>
              <SortTh list={list} by="used" className="px-3 py-2 text-left font-semibold">Used by</SortTh><SortTh list={list} by="goes" className="px-3 py-2 text-left font-semibold">Goes to</SortTh>
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((line) => (
                <tr key={`${line.kind}-${line.id}`} className="align-top">
                  <td className="px-3 py-2">
                    <span className="text-ps-ink">{line.number}</span><span className="text-ps-label">, {formatDate(line.dated)}</span>
                    <span className="block text-ps-label">{line.supplier}</span>
                    {WHAT[line.kind] && <span className="block text-2xs text-ps-label">{WHAT[line.kind]}</span>}
                    {line.earlier && <span className="block text-2xs text-state-attention">From an earlier month</span>}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
                    {line.takes_away ? "−" : ""}{formatPaise(headsTotal(line.eligible) + headsTotal(line.ineligible))}
                    {headsTotal(line.ineligible) !== 0 && <span className="block text-2xs text-ps-label">{formatPaise(headsTotal(line.ineligible))} not eligible</span>}
                  </td>
                  <td className="px-3 py-2">
                    <UsedBy line={line} offices={offices} open={asking === line.id} mayWrite={mayWrite} flight={flight} onOpen={(on) => setAsking(on ? line.id : null)} onAnswer={(keys) => answer(line, keys)} />
                  </td>
                  <td className="px-3 py-2">
                    <GoesTo line={line} />
                    {line.earlier && line.state === "ready" && mayWrite && !month.filed && (
                      <label className="mt-1 flex items-center gap-1.5 text-ps-body">
                        <input type="checkbox" checked={also.has(line.id)} onChange={(e) => onAlso(line.id, e.target.checked)} /> Send it out with {month.month}
                      </label>
                    )}
                    {line.state === "distributed" && month.filed && mayWrite && (line.kind === "bill" || line.kind === "transfer") && righting !== line.id && (
                      <Button variant="plain" size="none" className="mt-1 text-2xs text-link hover:underline" onClick={() => setRighting(line.id)}>It went to the wrong office</Button>
                    )}
                    {righting === line.id && <Gstr6PutRight part={part} line={line} onClose={() => setRighting(null)} />}
                  </td>
                </tr>
              ))}
              <NoMatchRow list={list} span={4} />
            </tbody>
          </table>
        </div>
      )}
      {month.not_shared.map((b) => <p key={b.id} className="max-w-prose text-xs text-state-attention">{b.number}, {b.supplier}: {b.why}</p>)}
    </section>
  );
}

function GoesTo({ line }: { line: IsdLine }) {
  return (
    <>
      {line.why && <p className="max-w-prose text-state-attention">{line.why}</p>}
      {line.shares.map((s) => <span key={s.recipient} className="block text-ps-body">{s.name}: {headsInWords(s.eligible) || headsInWords(s.ineligible)}</span>)}
      {line.shares[0]?.turnover_of && <span className="block text-2xs text-ps-label">On turnover in {line.shares[0].turnover_of}</span>}
      {line.caution && <p className="mt-1 max-w-prose text-2xs text-state-attention">{line.caution}</p>}
      {line.state === "distributed" && <span className="block text-2xs text-state-ready">Sent out</span>}
    </>
  );
}

function UsedBy({ line, offices, open, mayWrite, flight, onOpen, onAnswer }: {
  line: IsdLine; offices: IsdRecipient[]; open: boolean; mayWrite: boolean; flight: ReturnType<typeof useSingleFlight>["flight"]; onOpen: (on: boolean) => void; onAnswer: (keys: string[]) => Promise<void>;
}) {
  const [chosen, setChosen] = useState<string[]>(line.used_by ?? []);
  const said = usedByInWords(line.used_by, offices);
  if (line.takes_away && line.follows_its_bill) return <span className="text-ps-label">As its bill</span>;
  if (line.state === "distributed" || !mayWrite) return <span className="text-ps-body">{said ?? "Not said yet"}</span>;
  if (!open) {
    return (
      <div className="space-y-1">
        {said && <span className="block text-ps-body">{said}</span>}
        <div className="flex flex-wrap gap-2">
          {said !== "Everyone" && <Button size="sm" variant="outline" flight={flight} aria-label={`Everyone used ${line.number}`} onClick={() => onAnswer([])}>Everyone</Button>}
          <Button size="sm" variant="outline" aria-label={`Choose who used ${line.number}`} onClick={() => onOpen(true)}>{said ? "Change" : "Only some"}</Button>
        </div>
      </div>
    );
  }
  return (
    <fieldset className="space-y-1.5">
      <legend className="text-ps-label">Who used {line.number}</legend>
      {offices.map((r) => (
        <label key={r.key} className="flex items-center gap-1.5 text-ps-body">
          <input type="checkbox" checked={chosen.includes(r.key)} onChange={(e) => setChosen(e.target.checked ? [...chosen, r.key] : chosen.filter((k) => k !== r.key))} /> {r.name}
        </label>
      ))}
      <div className="flex gap-2">
        <Button size="sm" flight={flight} disabled={chosen.length === 0} onClick={() => onAnswer(chosen)}>Save</Button>
        <Button size="sm" variant="outline" onClick={() => onOpen(false)}>Cancel</Button>
      </div>
    </fieldset>
  );
}
