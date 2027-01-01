"use client";

/**
 * WHOSE CREDIT GOES BACK WHEN STOCK IS LOST (POST-B-223, CGST Act s.17(5)(h)).
 *
 * The credit given back is the credit that was taken on those goods, so the bills they came on are shown with the units taken from each. The oldest units on hand are proposed by the
 * server; a person who knows better changes the units. Every amount, every refusal and every sentence is the server's.
 */
import { useEffect, useState } from "react";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { writeOffCreditApi, type UnitsOnBill, type WriteOffCreditAnswer } from "@/lib/api/writeOffCredit";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { parseQuantity } from "@/lib/money/rupeeInput";
import { WhichGst } from "@/components/gst/WhichGst";

/** What the adjustment sends with it. `bills` null means nobody changed the server's proposal; `unreadable` is what stops the save while a box cannot be read. */
export interface WriteOffChoice { bills: UnitsOnBill[] | null; interstate: boolean | null; unreadable: string | null }
export const NOTHING_CHOSEN: WriteOffChoice = { bills: null, interstate: null, unreadable: null };

export function WriteOffCredit({ clientId, itemId, quantity, choice, onChoice }: {
  clientId: string; itemId: string; quantity: number; choice: WriteOffChoice; onChoice: (next: WriteOffChoice) => void;
}) {
  const [answer, setAnswer] = useState<WriteOffCreditAnswer | null>(null);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (choice.unreadable) return;
    let current = true;
    // A short wait, so a quantity being typed is asked about once and not at every key.
    const timer = setTimeout(async () => {
      try {
        const res = await writeOffCreditApi.ask(itemId, { client_id: clientId, quantity, bills: choice.bills, itc_reversal_is_interstate: choice.interstate ?? undefined });
        if (!current) return;
        if (!res.success) throw new Error(res.error ?? "The credit could not be worked out.");
        setAnswer(objectWithLists<WriteOffCreditAnswer>(res.data, "bills", "said"));
        setProblem(null);
      } catch (e) {
        if (current) setProblem(failureSentence(e, "The credit could not be worked out.", "read"));
      }
    }, 300);
    return () => { current = false; clearTimeout(timer); };
  }, [clientId, itemId, quantity, choice]);

  function change(billId: string, text: string) {
    const next = { ...typed, [billId]: text };
    setTyped(next);
    const bills: UnitsOnBill[] = [];
    for (const b of arrayOrEmpty<WriteOffCreditAnswer["bills"][number]>(answer?.bills)) {
      const said = (next[b.bill_id] ?? b.quantity ?? "").trim();
      if (said === "") continue;
      const units = parseQuantity(said);
      if (units === null) { onChoice({ ...choice, unreadable: `The units of bill ${b.bill_no} are not readable. Use digits, with up to three decimals.` }); return; }
      if (units > 0) bills.push({ bill_id: b.bill_id, quantity: units });
    }
    onChoice({ ...choice, bills, unreadable: null });
  }

  const bills = arrayOrEmpty<WriteOffCreditAnswer["bills"][number]>(answer?.bills);
  return (
    <section aria-label="Credit to give back" className="space-y-2 rounded-lg border border-ps-border p-2.5 text-xs text-ps-body">
      <p>The credit given back is what was taken on the bills these goods came on. The oldest units on hand are taken unless you change them.</p>
      {(choice.unreadable ?? problem) && <Callout tone="problem">{choice.unreadable ?? problem}</Callout>}
      {bills.length > 0 && (
        <div className="max-h-48 overflow-auto">
          <table className="w-full">
            <thead><tr className="border-b border-ps-border bg-ps-bg text-left text-ps-label"><th className="px-2 py-1">Bill</th><th className="px-2 py-1 text-right">On hand</th>
              <th className="px-2 py-1 text-right">Units lost</th><th className="px-2 py-1 text-right">Credit</th></tr></thead>
            <tbody>
              {bills.map((b) => (
                <tr key={b.bill_id} className="border-b border-ps-border">
                  <td className="px-2 py-1">{b.bill_no}<span className="block text-2xs text-ps-hint">{formatDate(b.bill_date)}</span></td>
                  <td className="px-2 py-1 text-right tabular-nums">{b.on_hand ?? "0"}</td>
                  <td className="w-20 px-2 py-1"><Input size="sm" inputMode="decimal" className="text-right tabular-nums" aria-label={`Units lost from bill ${b.bill_no}`}
                    value={typed[b.bill_id] ?? b.quantity ?? ""} onChange={(e) => change(b.bill_id, e.target.value)} /></td>
                  <td className="px-2 py-1 text-right tabular-nums">{formatPaise(b.credit_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {answer?.at_a_rate && (
        <div className="flex flex-wrap items-center gap-2">
          <span>The units on no bill were bought from</span>
          <WhichGst label="Where the units on no bill were bought" value={choice.interstate} onChange={(interstate) => onChoice({ ...choice, interstate })}
            ask="Choose…" yes="another State (IGST)" no="this client's own State (CGST and SGST)" />
        </div>
      )}
      {answer && (
        <p className="font-medium text-ps-ink">
          {formatPaise(answer.total_paise)} goes back: central tax {formatPaise(answer.cgst_paise)}, State tax {formatPaise(answer.sgst_paise)}, integrated tax {formatPaise(answer.igst_paise)}
          {answer.cess_paise > 0 && `, cess ${formatPaise(answer.cess_paise)}`}.
          {(answer.at_a_rate?.unsaid_paise ?? 0) > 0 && ` ${formatPaise(answer.at_a_rate?.unsaid_paise ?? 0)} more goes back once you say where the units on no bill were bought.`}
        </p>
      )}
      {arrayOrEmpty<string>(answer?.said).map((s) => <p key={s} className="text-2xs text-ps-hint">{s}</p>)}
    </section>
  );
}
