"use client";

/** What was deducted in the month, each with its ledger entry. One made by mistake is taken back while the return is not filed (POST-B-102). */
import { useState } from "react";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { Gstr7Document } from "@/components/gst/Gstr7Document";
import type { Gstr7Part } from "@/components/gst/Gstr7Panel";
import { failureSentence } from "@/lib/api/failureSentence";
import { gstTdsApi, type Deduction } from "@/lib/api/gstTds";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";
import { headsInWords } from "@/lib/gst/isdMonth";
import { formatPaise } from "@/lib/money/format";
import { useList } from "@/lib/table/useList";

const NOT_BACK = "It was not taken back.";

export function Gstr7Deducted(part: Gstr7Part) {
  const { clientId, month, mayWrite, onDone, onProblem } = part;
  const [typing, setTyping] = useState(false);
  const { flight } = useSingleFlight();
  const open = mayWrite && !month.filed;
  const list = useList(month.deductions, { on: (d) => d.on, supplier: (d) => `${d.supplier} ${d.number} ${d.voucher_no}`, from: (d) => d.liable_paise, tax: (d) => d.tax_paise });

  async function takeBack(d: Deduction) {
    if (!(await confirmDialog({ title: `Take back ${d.voucher_no}?`, confirmLabel: "Take it back", message: `Its ledger entry is reversed and ${d.supplier} is owed ${formatPaise(d.tax_paise)} again. The number is not used again.` }))) return;
    onProblem(null);
    try {
      const res = await gstTdsApi.takeBack(clientId, d.id);
      if (!res.success) { onProblem(res.error ?? NOT_BACK); return; }
      await onDone(`${d.voucher_no} is taken back.`);
    } catch (e) { onProblem(failureSentence(e, NOT_BACK, "write")); }
  }

  return (
    <section aria-label="What was deducted" className="space-y-2">
      <h4 className="text-xs font-semibold text-ps-ink">2. What was deducted in {month.month}</h4>
      {month.deductions.length === 0 ? <p className="text-xs text-ps-label">Nothing yet.</p> : (
        <div className="overflow-x-auto rounded-lg border border-ps-border">
          <ListSearch list={list} label="Search the deductions" of={clientId} />
          <table className="w-full text-xs">
            <thead><tr className="bg-ps-bg text-left text-ps-label">
              <SortTh list={list} by="on" className="px-3 py-2 text-left font-semibold">Deducted on</SortTh><SortTh list={list} by="supplier" className="px-3 py-2 text-left font-semibold">Supplier</SortTh>
              <SortTh list={list} by="from" className="px-3 py-2 text-right font-semibold">From</SortTh><SortTh list={list} by="tax" className="px-3 py-2 text-left font-semibold">Tax</SortTh>
              <th scope="col" className="px-3 py-2 text-right font-semibold"><span className="sr-only">Take it back</span></th>
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((d) => (
                <tr key={d.id} className="align-top">
                  <td className="whitespace-nowrap px-3 py-2 text-ps-body">{formatDate(d.on)}<span className="block font-mono text-2xs text-ps-label">{d.voucher_no}</span></td>
                  <td className="px-3 py-2 text-ps-ink">{d.supplier}<span className="block text-2xs text-ps-label">{d.number}, {formatDate(d.dated)}{d.amendment ? ". A row of an earlier return, said again" : ""}</span></td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-ps-body">{formatPaise(d.liable_paise)}</td><td className="px-3 py-2 text-ps-body">{headsInWords(d) || "None"}</td>
                  <td className="px-3 py-2 text-right">{open && <Button variant="plain" size="none" flight={flight} className="text-2xs text-link hover:underline" aria-label={`Take back ${d.voucher_no}`} onClick={() => takeBack(d)}>Take back</Button>}</td>
                </tr>
              ))}
              <NoMatchRow list={list} span={5} />
            </tbody>
          </table>
        </div>
      )}
      {open && !typing && <Button size="sm" variant="outline" onClick={() => setTyping(true)}><Plus size={13} /> Deduct from an advance or an older bill</Button>}
      {typing && <Gstr7Document part={part} onClose={() => setTyping(false)} />}
    </section>
  );
}
